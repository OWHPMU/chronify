"""Read-only noun-family analysis for Chronify's candidate review experiment."""

import re
from collections import Counter, defaultdict

import stanza

from text_matching import contains_literal_word


NOUN_POS = {"NOUN", "PROPN"}
NON_NOUN_POS = {"ADJ", "ADV", "AUX", "INTJ", "PART", "VERB"}
WORD_LETTERS = "A-Za-zÄÖÜäöüß"


def get_family_nlp():
    """Build the lemma-enabled pipeline used only for family analysis."""
    return stanza.Pipeline(
        "de",
        processors="tokenize,pos,lemma",
        download_method=None,
        use_gpu=False,
        verbose=False
    )


def analyze_candidate_forms(candidates, nlp=None):
    """Return Stanza POS/lemma evidence while retaining each surface form."""
    sorted_candidates = sorted(set(candidates), key=_alphabetical_key)
    if not sorted_candidates:
        return {}

    if nlp is None:
        nlp = get_family_nlp()

    documents = [
        stanza.Document([], text=candidate)
        for candidate in sorted_candidates
    ]
    analyzed_documents = nlp.bulk_process(documents)
    analyses = {}

    for candidate, document in zip(sorted_candidates, analyzed_documents):
        words = [
            word
            for sentence in document.sentences
            for word in sentence.words
        ]
        if len(words) == 1 and words[0].text == candidate:
            analyses[candidate] = {
                "upos": words[0].upos,
                "lemma": words[0].lemma
            }
        else:
            analyses[candidate] = {
                "upos": None,
                "lemma": None
            }

    return analyses


def analyze_contextual_evidence(
    candidates,
    sources,
    nlp=None,
    report_progress=False
):
    """Aggregate family evidence from complete current-corpus source texts."""
    candidates = set(candidates)
    evidence = {
        candidate: _empty_evidence()
        for candidate in candidates
    }
    source_count = len(sources) if report_progress else None
    if report_progress:
        print("Analysiere linguistische Zusammenhänge ...", flush=True)
        if source_count == 0:
            print("  0/0 – fertig.", flush=True)
            print()
    if not candidates:
        if report_progress and source_count:
            print(f"  {source_count}/{source_count} – fertig.", flush=True)
            print()
        return evidence

    if nlp is None:
        nlp = get_family_nlp()

    for current_source, source in enumerate(sources, start=1):
        text = source["text"]
        document = nlp(text)
        for sentence in document.sentences:
            for word in sentence.words:
                if word.text not in candidates:
                    continue

                candidate_evidence = evidence[word.text]
                occurrence_type = _classify_occurrence(
                    text,
                    word,
                    candidates
                )
                candidate_evidence[occurrence_type] += 1
                if occurrence_type == "noun":
                    candidate_evidence["noun_lemmas"][word.lemma] += 1
                _remember_example(
                    candidate_evidence,
                    occurrence_type,
                    source,
                    sentence.text,
                    word
                )

        if report_progress:
            if current_source == source_count:
                print(
                    f"  {current_source}/{source_count} – fertig.",
                    flush=True
                )
                print()
            elif current_source % 10 == 0:
                print(f"  {current_source}/{source_count}", flush=True)

    return evidence


def find_searchable_candidates(candidates, sources):
    """Return candidates whose spelling occurs in searchable source text."""
    candidates = set(candidates)
    searchable_candidates = set()

    for source in sources:
        text = source["text"]
        searchable_candidates.update(
            candidate
            for candidate in candidates - searchable_candidates
            if contains_literal_word(text, candidate)
        )

    return searchable_candidates


def plan_initial_noun_family_states(
    candidates,
    evidence,
    locked_candidates=None,
    corpus_present_candidates=None
):
    """Plan initial ?+/-/*- states without changing a candidate ledger."""
    observed_candidates = set(candidates)
    locked_candidates = set(locked_candidates or ())
    corpus_present_candidates = set(corpus_present_candidates or ())
    candidates = observed_candidates | locked_candidates
    fixed_negatives = {}
    ambiguous_case_candidates = {}

    case_groups = defaultdict(list)
    for candidate in candidates:
        case_groups[candidate.casefold()].append(candidate)

    safe_case_edges = []
    for forms in case_groups.values():
        if len(forms) < 2:
            continue

        safe_forms = []
        for form in forms:
            decision, reason = _case_candidate_decision(evidence[form])
            if decision == "safe":
                safe_forms.append(form)
            elif decision == "fixed":
                fixed_negatives[form] = reason
            else:
                ambiguous_case_candidates[form] = reason

        for form in safe_forms[1:]:
            safe_case_edges.append((safe_forms[0], form, "CASE"))

    lemma_groups = defaultdict(list)
    for candidate in candidates:
        candidate_evidence = evidence[candidate]
        if (
            candidate in fixed_negatives
            or candidate_evidence["noun"] == 0
            or candidate_evidence["non_noun"] > 0
        ):
            continue
        for lemma in candidate_evidence["noun_lemmas"]:
            lemma_groups[lemma].append(candidate)

    absent_locked_candidates = (
        locked_candidates - corpus_present_candidates
    )
    contextual_evidence_candidates = (
        observed_candidates
        | (locked_candidates & corpus_present_candidates)
    )
    supported_absent_locked_candidates = set()
    for candidate in contextual_evidence_candidates:
        candidate_evidence = evidence[candidate]
        if (
            candidate_evidence["noun"] == 0
            or candidate_evidence["non_noun"] > 0
        ):
            continue
        for lemma in candidate_evidence["noun_lemmas"]:
            if lemma in absent_locked_candidates:
                if lemma not in lemma_groups[lemma]:
                    lemma_groups[lemma].append(lemma)
                supported_absent_locked_candidates.add(lemma)

    lemma_edges = []
    for forms in lemma_groups.values():
        for form in forms[1:]:
            lemma_edges.append((forms[0], form, "LEMMA"))

    families = _build_contextual_families(
        candidates - set(fixed_negatives),
        safe_case_edges + lemma_edges,
        evidence,
        supported_absent_locked_candidates
    )
    states = {candidate: "?+" for candidate in candidates}
    for family in families:
        for member in family["members"]:
            states[member] = (
                "?+"
                if member == family["representative"]
                else "-"
            )
    for candidate in fixed_negatives:
        states[candidate] = "*-"

    return {
        "states": states,
        "families": families,
        "fixed_negatives": fixed_negatives,
        "ambiguous_case_candidates": ambiguous_case_candidates,
        "supported_absent_locked_candidates": (
            supported_absent_locked_candidates
        ),
        "evidence": evidence
    }


def _empty_evidence():
    return {
        "noun": 0,
        "non_noun": 0,
        "compound_fragment": 0,
        "ambiguous": 0,
        "noun_lemmas": Counter(),
        "examples": {}
    }


def _classify_occurrence(text, word, candidates):
    if _is_confirmed_compound_fragment(
        text,
        word.start_char,
        word.text,
        candidates
    ):
        return "compound_fragment"
    if word.upos in NOUN_POS:
        return "noun"
    if word.upos in NON_NOUN_POS:
        return "non_noun"
    return "ambiguous"


def _is_confirmed_compound_fragment(text, start, surface, candidates):
    if not surface.islower():
        return False

    before = text[max(0, start - 120):start]
    direct_match = re.search(
        rf"([{WORD_LETTERS}]{{2,}})-\s*$",
        before
    )
    if direct_match:
        return True

    separated_match = re.search(
        rf"([{WORD_LETTERS}]{{3,}})-[\s\S]{{1,80}}$",
        before
    )
    if not separated_match:
        return False

    reconstructed = separated_match.group(1) + surface
    candidate_spellings = {
        candidate.casefold()
        for candidate in candidates
    }
    return reconstructed.casefold() in candidate_spellings


def _remember_example(evidence, occurrence_type, source, context, word):
    if occurrence_type in evidence["examples"]:
        return
    evidence["examples"][occurrence_type] = {
        "source_type": source["source_type"],
        "source": source["source"],
        "context": " ".join(context.split())[:300],
        "lemma": word.lemma,
        "upos": word.upos
    }


def _case_candidate_decision(evidence):
    relevant_count = (
        evidence["noun"]
        + evidence["non_noun"]
        + evidence["ambiguous"]
    )
    total_count = relevant_count + evidence["compound_fragment"]

    if total_count and evidence["compound_fragment"] == total_count:
        return "fixed", "COMPOUND_FRAGMENT"
    if evidence["noun"] and not evidence["non_noun"]:
        return "safe", None
    if (
        not evidence["noun"]
        and evidence["non_noun"] >= 2
        and evidence["non_noun"] / max(1, relevant_count) >= 0.8
    ):
        return "fixed", "NON_NOUN"
    if not total_count:
        return "ambiguous", "no current-corpus occurrence evidence"
    if evidence["noun"] and evidence["non_noun"]:
        return "ambiguous", "mixed noun and non-noun context"
    if evidence["compound_fragment"]:
        return "ambiguous", "compound fragments mixed with other evidence"
    return "ambiguous", "insufficient reliable noun evidence"


def _build_contextual_families(
    candidates,
    edges,
    evidence,
    supported_absent_locked_candidates=None
):
    supported_absent_locked_candidates = set(
        supported_absent_locked_candidates or ()
    )
    parents = {candidate: candidate for candidate in candidates}

    def find(candidate):
        while parents[candidate] != candidate:
            parents[candidate] = parents[parents[candidate]]
            candidate = parents[candidate]
        return candidate

    for left, right, _ in edges:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    components = defaultdict(list)
    for candidate in candidates:
        components[find(candidate)].append(candidate)

    families = []
    for members in components.values():
        if len(members) < 2:
            continue
        member_set = set(members)
        reasons = {
            reason
            for left, right, reason in edges
            if left in member_set and right in member_set
        }
        representative = _select_contextual_representative(
            members,
            evidence,
            supported_absent_locked_candidates
        )
        families.append({
            "representative": representative,
            "members": sorted(members, key=_alphabetical_key),
            "reasons": reasons
        })
    return sorted(
        families,
        key=lambda family: _alphabetical_key(family["representative"])
    )


def _select_contextual_representative(
    members,
    evidence,
    supported_absent_locked_candidates=None
):
    supported_absent_locked_candidates = set(
        supported_absent_locked_candidates or ()
    )
    exact_lemma_forms = [
        member
        for member in members
        if (
            member in supported_absent_locked_candidates
            or member in evidence[member]["noun_lemmas"]
        )
    ]
    if exact_lemma_forms:
        return min(exact_lemma_forms, key=_representative_key)

    noun_forms = [
        member
        for member in members
        if evidence[member]["noun"]
    ]
    return min(noun_forms or members, key=_representative_key)


def detect_noun_families(candidates, analyses):
    """Detect transitive CASE/LEMMA families among observed candidates."""
    candidates = set(candidates)
    parents = {candidate: candidate for candidate in candidates}
    edges = []

    def find(candidate):
        while parents[candidate] != candidate:
            parents[candidate] = parents[parents[candidate]]
            candidate = parents[candidate]
        return candidate

    def connect(left, right, reason):
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root
        edges.append((left, right, reason))

    case_groups = defaultdict(list)
    for candidate in candidates:
        case_groups[candidate.casefold()].append(candidate)

    for forms in case_groups.values():
        for form in forms[1:]:
            connect(forms[0], form, "CASE")

    lemma_groups = defaultdict(list)
    for candidate in candidates:
        analysis = analyses[candidate]
        if analysis["upos"] in NOUN_POS and analysis["lemma"]:
            lemma_groups[analysis["lemma"]].append(candidate)

    for forms in lemma_groups.values():
        for form in forms[1:]:
            connect(forms[0], form, "LEMMA")

    components = defaultdict(list)
    for candidate in candidates:
        components[find(candidate)].append(candidate)

    families = []
    for members in components.values():
        if len(members) < 2:
            continue

        member_set = set(members)
        reasons = {
            reason
            for left, right, reason in edges
            if left in member_set and right in member_set
        }
        representative, exact_lemma = _select_representative(
            members,
            analyses,
            reasons
        )
        suspicious = _suspicious_reasons(
            members,
            analyses,
            reasons,
            exact_lemma
        )
        families.append({
            "representative": representative,
            "members": sorted(members, key=_alphabetical_key),
            "reasons": reasons,
            "suspicious": suspicious
        })

    return sorted(
        families,
        key=lambda family: _alphabetical_key(family["representative"])
    )


def _select_representative(members, analyses, reasons):
    exact_lemma_forms = [
        member
        for member in members
        if analyses[member]["upos"] in NOUN_POS
        and analyses[member]["lemma"] == member
    ]
    if exact_lemma_forms:
        representative = min(exact_lemma_forms, key=_representative_key)
        if "CASE" in reasons:
            case_variants = [
                member
                for member in members
                if member.casefold() == representative.casefold()
            ]
            representative = min(case_variants, key=_representative_key)
        exact_lemma = analyses[representative]["lemma"] == representative
        return representative, exact_lemma

    lemma_like_forms = [
        member
        for member in members
        if analyses[member]["upos"] in NOUN_POS
        and analyses[member]["lemma"]
        and analyses[member]["lemma"].casefold() == member.casefold()
    ]
    if lemma_like_forms:
        return min(lemma_like_forms, key=_representative_key), False

    return min(members, key=_representative_key), False


def _representative_key(candidate):
    naturally_capitalized = candidate[:1].isupper() and (
        not candidate[1:] or candidate[1:].islower()
    )
    return (
        not naturally_capitalized,
        len(candidate),
        candidate.casefold(),
        candidate
    )


def _alphabetical_key(candidate):
    return candidate.casefold(), candidate


def _suspicious_reasons(members, analyses, reasons, exact_lemma):
    suspicious = []
    if len(members) >= 5:
        suspicious.append("unusually many forms")
    if reasons == {"CASE", "LEMMA"} and len(members) >= 3:
        suspicious.append("non-trivial CASE + LEMMA chain")
    if not exact_lemma:
        suspicious.append("no observed exact lemma form")

    unusual_capitalization = any(
        not member.islower()
        and not (
            member[:1].isupper()
            and (not member[1:] or member[1:].islower())
        )
        for member in members
    )
    if unusual_capitalization:
        suspicious.append("unusual capitalization")

    case_keys = {member.casefold() for member in members}
    for case_key in case_keys:
        case_members = [
            member for member in members
            if member.casefold() == case_key
        ]
        case_pos = {
            analyses[member]["upos"]
            for member in case_members
        }
        if len(case_pos) > 1:
            suspicious.append("different POS within CASE connection")
            break

    noun_lemmas = {
        analyses[member]["lemma"]
        for member in members
        if analyses[member]["upos"] in NOUN_POS
        and analyses[member]["lemma"]
    }
    if "CASE" in reasons and len(noun_lemmas) > 1:
        suspicious.append("unusual lemma behavior")

    return suspicious


def print_family_report(candidates, families, limit=100):
    candidate_count = len(set(candidates))
    represented_count = sum(len(family["members"]) for family in families)
    family_count = len(families)
    derivatives = represented_count - family_count
    ungrouped_count = candidate_count - represented_count
    resulting_count = family_count + ungrouped_count
    percentage = (
        derivatives / candidate_count * 100
        if candidate_count else 0.0
    )

    print("NOUN-FAMILY DRY RUN (no files will be changed)")
    print()
    print(f"Current automatically positive candidate count: {candidate_count}")
    print(f"Safe noun/proper-noun families found: {family_count}")
    print(f"Candidates represented by those families: {represented_count}")
    print(f"Representatives that would remain in TO REVIEW: {family_count}")
    print(f"Derivatives that would move to REVIEWED as `-`: {derivatives}")
    print(f"Positive candidates not part of a multi-member safe family: {ungrouped_count}")
    print(f"Estimated resulting positive TO REVIEW count: {resulting_count}")
    print(f"Estimated reduction in positive TO REVIEW rows: {derivatives}")
    print(f"Estimated reduction percentage: {percentage:.2f}%")
    print()
    print(f"FAMILY EXAMPLES (up to {limit})")
    print()

    for family in families[:limit]:
        _print_family(family)

    omitted = max(0, family_count - limit)
    if omitted:
        print(f"Additional families omitted: {omitted}")
        print()

    suspicious = [family for family in families if family["suspicious"]]
    print("REVIEW-WORTHY / SUSPICIOUS FAMILIES")
    print()
    if not suspicious:
        print("None")
        print()
    for family in suspicious:
        _print_family(family, include_suspicious=True)


def _print_family(family, include_suspicious=False):
    print(f"Representative: {family['representative']}")
    print(f"Reason: {' + '.join(sorted(family['reasons']))}")
    if include_suspicious:
        print(f"Review flags: {'; '.join(family['suspicious'])}")
    for member in family["members"]:
        print(f"  {member}")
    print()
