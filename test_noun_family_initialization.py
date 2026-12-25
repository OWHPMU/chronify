import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import chronify
from noun_families import (
    find_searchable_candidates,
    plan_initial_noun_family_states
)


def evidence(noun=0, non_noun=0, fragments=0, ambiguous=0, lemmas=None):
    return {
        "noun": noun,
        "non_noun": non_noun,
        "compound_fragment": fragments,
        "ambiguous": ambiguous,
        "noun_lemmas": Counter(lemmas or {}),
        "examples": {}
    }


class InitialNounFamilyStateTests(unittest.TestCase):
    def plan(self, candidate_evidence):
        return plan_initial_noun_family_states(
            candidate_evidence,
            candidate_evidence
        )

    def assert_states(self, candidate_evidence, expected):
        self.assertEqual(self.plan(candidate_evidence)["states"], expected)

    def test_ordinary_noun_families(self):
        candidate_evidence = {
            "Abzug": evidence(noun=1, lemmas={"Abzug": 1}),
            "Abzugs": evidence(noun=1, lemmas={"Abzug": 1}),
            "Abrechnung": evidence(noun=1, lemmas={"Abrechnung": 1}),
            "Abrechnungen": evidence(noun=1, lemmas={"Abrechnung": 1}),
            "Veranlagungszeitraum": evidence(
                noun=1,
                lemmas={"Veranlagungszeitraum": 1}
            ),
            "Veranlagungszeiträume": evidence(
                noun=1,
                lemmas={"Veranlagungszeitraum": 1}
            )
        }
        self.assert_states(candidate_evidence, {
            "Abzug": "?+",
            "Abzugs": "-",
            "Abrechnung": "?+",
            "Abrechnungen": "-",
            "Veranlagungszeitraum": "?+",
            "Veranlagungszeiträume": "-"
        })

    def test_larger_noun_paradigm(self):
        forms = {"Antrag", "Antrages", "Antrags", "Anträge", "Anträgen"}
        candidate_evidence = {
            form: evidence(noun=1, lemmas={"Antrag": 1})
            for form in forms
        }
        expected = {form: "-" for form in forms}
        expected["Antrag"] = "?+"
        self.assert_states(candidate_evidence, expected)

    def test_split_vater_is_fixed_but_inflection_is_unlocked(self):
        candidate_evidence = {
            "Vater": evidence(noun=2, lemmas={"Vater": 2}),
            "Vaters": evidence(noun=1, lemmas={"Vater": 1}),
            "vater": evidence(fragments=2)
        }
        plan = self.plan(candidate_evidence)
        self.assertEqual(plan["states"], {
            "Vater": "?+", "Vaters": "-", "vater": "*-"
        })
        self.assertEqual(
            plan["fixed_negatives"]["vater"],
            "COMPOUND_FRAGMENT"
        )

    def test_clear_noun_verb_case_variant_is_fixed(self):
        candidate_evidence = {
            "Verfahren": evidence(noun=1, lemmas={"Verfahren": 1}),
            "verfahren": evidence(non_noun=2)
        }
        plan = self.plan(candidate_evidence)
        self.assertEqual(plan["states"], {
            "Verfahren": "?+", "verfahren": "*-"
        })
        self.assertEqual(plan["fixed_negatives"]["verfahren"], "NON_NOUN")

    def test_mixed_case_evidence_remains_independently_reviewable(self):
        candidate_evidence = {
            "Übrigen": evidence(noun=1, lemmas={"Übrige": 1}),
            "übrigen": evidence(noun=1, non_noun=7, lemmas={"Übrig": 1})
        }
        plan = self.plan(candidate_evidence)
        self.assertEqual(plan["states"], {
            "Übrigen": "?+", "übrigen": "?+"
        })
        self.assertIn("übrigen", plan["ambiguous_case_candidates"])

    def test_polite_form_with_overwhelming_non_noun_evidence_is_fixed(self):
        candidate_evidence = {
            "Bitte": evidence(noun=2, non_noun=1, lemmas={"Bitte": 2}),
            "bitte": evidence(non_noun=9, ambiguous=1)
        }
        plan = self.plan(candidate_evidence)
        self.assertEqual(plan["states"]["bitte"], "*-")
        self.assertEqual(plan["fixed_negatives"]["bitte"], "NON_NOUN")
        self.assertEqual(plan["states"]["Bitte"], "?+")

    def test_compound_and_component_remain_independent(self):
        candidate_evidence = {
            "Kosten": evidence(noun=1, lemmas={"Kosten": 1}),
            "Werbungskosten": evidence(noun=1, lemmas={"Werbungskosten": 1}),
            "kosten": evidence(fragments=1)
        }
        self.assert_states(candidate_evidence, {
            "Kosten": "?+", "Werbungskosten": "?+", "kosten": "*-"
        })

    def test_independent_noun_prevents_compound_fragment_exclusion(self):
        candidate_evidence = {
            "Kosten": evidence(noun=1, lemmas={"Kosten": 1}),
            "kosten": evidence(noun=1, fragments=1, lemmas={"kosten": 1})
        }
        plan = self.plan(candidate_evidence)
        self.assertNotEqual(plan["states"]["kosten"], "*-")
        self.assertNotIn("kosten", plan["fixed_negatives"])

    def test_proper_name_case_variants_can_group(self):
        candidate_evidence = {
            "Permanent": evidence(noun=3, ambiguous=1, lemmas={"Permanent": 3}),
            "PERMANENT": evidence(noun=1, lemmas={"PERMANENT": 1})
        }
        plan = self.plan(candidate_evidence)
        self.assertEqual(plan["states"]["Permanent"], "?+")
        self.assertEqual(plan["states"]["PERMANENT"], "-")

    def test_adjectives_and_unrelated_compounds_do_not_group(self):
        candidate_evidence = {
            "abschließend": evidence(non_noun=2),
            "abschließende": evidence(non_noun=2),
            "abschließenden": evidence(non_noun=2),
            "Abrechnung": evidence(noun=1, lemmas={"Abrechnung": 1}),
            "Abrechnungsfehler": evidence(
                noun=1, lemmas={"Abrechnungsfehler": 1}
            ),
            "Abrechnungsbelege": evidence(
                noun=1, lemmas={"Abrechnungsbeleg": 1}
            ),
            "EURBeiträge": evidence(noun=1, lemmas={"EURBeiträge": 1}),
            "Beiträge": evidence(noun=1, lemmas={"Beitrag": 1})
        }
        plan = self.plan(candidate_evidence)
        self.assertTrue(all(state == "?+" for state in plan["states"].values()))


class TeekesselchenInitializationTests(unittest.TestCase):
    def test_accepted_noun_lemma_grouping(self):
        groups = [
            {"Bank", "Bänke", "Banken"},
            {"Band", "Bände", "Bänder"},
            {"Gehalt", "Gehälter", "Gehalte"},
            {"Schild", "Schilder", "Schilde"},
            {"Strauß", "Sträuße", "Strauße"},
            {"Ton", "Töne", "Tone"}
        ]
        candidate_evidence = {}
        for group in groups:
            representative = min(group, key=lambda form: (len(form), form))
            for form in group:
                candidate_evidence[form] = evidence(
                    noun=1,
                    lemmas={representative: 1}
                )
        plan = plan_initial_noun_family_states(
            candidate_evidence,
            candidate_evidence
        )
        self.assertEqual(len(plan["families"]), len(groups))
        self.assertEqual(sum(state == "-" for state in plan["states"].values()), 12)


class LockedCandidateFamilyPlanningTests(unittest.TestCase):
    def plan(
        self,
        observed,
        locked=(),
        present=(),
        candidate_evidence=None
    ):
        candidate_evidence = candidate_evidence or {
            "Antrag": evidence(),
            "Anträge": evidence(noun=1, lemmas={"Antrag": 1}),
            "Anträgen": evidence(noun=1, lemmas={"Antrag": 1})
        }
        return plan_initial_noun_family_states(
            observed,
            candidate_evidence,
            locked_candidates=locked,
            corpus_present_candidates=present
        )

    def test_absent_locked_exact_lemma_can_represent_family(self):
        plan = self.plan(
            {"Anträge", "Anträgen"},
            locked={"Antrag"}
        )
        self.assertEqual(plan["families"], [{
            "representative": "Antrag",
            "members": ["Antrag", "Anträge", "Anträgen"],
            "reasons": {"LEMMA"}
        }])
        self.assertEqual(
            plan["supported_absent_locked_candidates"],
            {"Antrag"}
        )
        self.assertEqual(plan["evidence"]["Antrag"], evidence())

    def test_absent_lock_without_lemma_support_remains_independent(self):
        candidate_evidence = {
            "Datenschutz": evidence(),
            "Anträge": evidence(noun=1, lemmas={"Antrag": 1})
        }
        plan = self.plan(
            {"Anträge"},
            locked={"Datenschutz"},
            candidate_evidence=candidate_evidence
        )
        self.assertEqual(plan["families"], [])
        self.assertEqual(plan["supported_absent_locked_candidates"], set())

    def test_casefold_similarity_does_not_attach_absent_lock(self):
        candidate_evidence = {
            "Airbnb": evidence(),
            "AirBnB": evidence(noun=1, lemmas={"AirBnB": 1})
        }
        plan = self.plan(
            {"AirBnB"},
            locked={"Airbnb"},
            candidate_evidence=candidate_evidence
        )
        self.assertEqual(plan["families"], [])

    def test_mixed_context_does_not_support_absent_lock(self):
        candidate_evidence = {
            "Antrag": evidence(),
            "Anträge": evidence(
                noun=1,
                non_noun=1,
                lemmas={"Antrag": 1}
            )
        }
        plan = self.plan(
            {"Anträge"},
            locked={"Antrag"},
            candidate_evidence=candidate_evidence
        )
        self.assertEqual(plan["families"], [])

    def test_deleted_lock_is_not_reconstructed_from_current_lemma(self):
        candidate_evidence = {
            "Anträge": evidence(noun=1, lemmas={"Antrag": 1}),
            "Anträgen": evidence(noun=1, lemmas={"Antrag": 1})
        }
        plan = self.plan(
            {"Anträge", "Anträgen"},
            candidate_evidence=candidate_evidence
        )
        family = plan["families"][0]
        self.assertNotIn("Antrag", family["members"])
        self.assertEqual(family["representative"], "Anträge")

    def test_present_locked_candidate_uses_factual_contextual_evidence(self):
        candidate_evidence = {
            "Antrag": evidence(noun=1, lemmas={"Antrag": 1}),
            "Anträge": evidence(noun=1, lemmas={"Antrag": 1})
        }
        plan = self.plan(
            {"Anträge"},
            locked={"Antrag"},
            present={"Antrag"},
            candidate_evidence=candidate_evidence
        )
        self.assertEqual(plan["families"][0]["representative"], "Antrag")
        self.assertEqual(
            plan["supported_absent_locked_candidates"],
            set()
        )

    def test_present_locked_candidate_can_support_absent_locked_lemma(self):
        candidate_evidence = {
            "Antrag": evidence(),
            "Anträge": evidence(noun=1, lemmas={"Antrag": 1})
        }
        plan = self.plan(
            set(),
            locked={"Antrag", "Anträge"},
            present={"Anträge"},
            candidate_evidence=candidate_evidence
        )
        self.assertEqual(plan["families"], [{
            "representative": "Antrag",
            "members": ["Antrag", "Anträge"],
            "reasons": {"LEMMA"}
        }])
        self.assertEqual(
            plan["supported_absent_locked_candidates"],
            {"Antrag"}
        )

    def test_mixed_present_locked_evidence_cannot_support_absent_lock(self):
        candidate_evidence = {
            "Antrag": evidence(),
            "Anträge": evidence(
                noun=1,
                non_noun=1,
                lemmas={"Antrag": 1}
            )
        }
        plan = self.plan(
            set(),
            locked={"Antrag", "Anträge"},
            present={"Anträge"},
            candidate_evidence=candidate_evidence
        )
        self.assertEqual(plan["families"], [])
        self.assertEqual(plan["supported_absent_locked_candidates"], set())

    def test_searchable_presence_is_independent_of_candidate_discovery(self):
        sources = [{
            "source_type": "EML",
            "source": "synthetic.eml",
            "text": "Der Antrag ist weiterhin im Text enthalten."
        }]
        self.assertEqual(
            find_searchable_candidates({"Antrag", "Datenschutz"}, sources),
            {"Antrag"}
        )

        plan = self.plan(
            {"Anträge", "Anträgen"},
            locked={"Antrag"},
            present={"Antrag"}
        )
        self.assertEqual(plan["supported_absent_locked_candidates"], set())
        self.assertNotIn(
            "Antrag",
            set().union(*(
                set(family["members"])
                for family in plan["families"]
            ))
        )


class LedgerInitializationTests(unittest.TestCase):
    def test_planned_states_apply_only_to_semantic_initial_creation(self):
        with TemporaryDirectory() as temporary_directory:
            ledger = Path(temporary_directory) / "topic_candidates.txt"
            with patch.object(chronify, "TOPIC_CANDIDATES_FILE", str(ledger)):
                entries, _ = chronify.update_topic_candidate_ledger(
                    {"Abzug", "Abzugs", "verfahren"},
                    {"Fehlerwort"},
                    initial_candidate_states={
                        "Abzug": "?+",
                        "Abzugs": "-",
                        "verfahren": "*-"
                    }
                )
                self.assertEqual(entries["Abzug"], ("?+", "TO REVIEW"))
                self.assertEqual(entries["Abzugs"], ("-", "REVIEWED"))
                self.assertEqual(entries["verfahren"], ("*-", "REVIEWED"))
                self.assertEqual(entries["Fehlerwort"], ("-", "REVIEWED"))

                entries, _ = chronify.update_topic_candidate_ledger(
                    {"Abzug", "Abzugs", "Neuwort", "verfahren"},
                    set(),
                    initial_candidate_states={"Neuwort": "-"}
                )
                self.assertEqual(entries["Neuwort"], ("?+", "TO REVIEW"))
                self.assertEqual(entries["Abzugs"], ("-", "REVIEWED"))
                self.assertEqual(entries["verfahren"], ("*-", "REVIEWED"))


class LedgerReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.ledger = Path(
            self.temporary_directory.name
        ) / "topic_candidates.txt"
        self.ledger_patch = patch.object(
            chronify,
            "TOPIC_CANDIDATES_FILE",
            str(self.ledger)
        )
        self.ledger_patch.start()
        self.addCleanup(self.ledger_patch.stop)

    def write_entries(self, states):
        chronify.write_topic_candidate_ledger(
            str(self.ledger),
            {
                word: (
                    prefix,
                    "TO REVIEW" if prefix in {"?+", "?-"} else "REVIEWED"
                )
                for word, prefix in states.items()
            }
        )

    def write_ledger_entries(self, entries):
        chronify.write_topic_candidate_ledger(str(self.ledger), entries)

    def family_plan(self, forms, representative="Antrag"):
        candidate_evidence = {
            form: evidence(noun=1, lemmas={representative: 1})
            for form in forms
        }
        return plan_initial_noun_family_states(
            candidate_evidence,
            candidate_evidence
        )

    def locked_family_plan(self, observed, locked, present=()):
        candidate_evidence = {
            form: evidence(noun=1, lemmas={"Antrag": 1})
            for form in observed
        }
        for form in locked:
            candidate_evidence.setdefault(form, evidence())
        return plan_initial_noun_family_states(
            observed,
            candidate_evidence,
            locked_candidates=locked,
            corpus_present_candidates=present
        )

    def reconcile(self, accepted, rejected=(), family_plan=None):
        entries, review_required = chronify.update_topic_candidate_ledger(
            set(accepted),
            set(rejected),
            family_plan=family_plan
        )
        states = {word: prefix for word, (prefix, _) in entries.items()}
        return states, review_required

    def test_representative_states_propagate_to_unlocked_derivative(self):
        cases = [
            ("+", "+"),
            ("?+", "-"),
            ("-", "-"),
            ("*+", "+"),
            ("*-", "-")
        ]
        for representative_state, expected_derivative in cases:
            with self.subTest(representative_state=representative_state):
                self.write_entries({
                    "Antrag": representative_state,
                    "Anträge": "+"
                })
                states, _ = self.reconcile(
                    {"Antrag", "Anträge"},
                    family_plan=self.family_plan({"Antrag", "Anträge"})
                )
                self.assertEqual(states["Anträge"], expected_derivative)

    def test_locked_derivatives_are_untouched(self):
        for derivative_state in ("*+", "*-"):
            with self.subTest(derivative_state=derivative_state):
                self.write_entries({
                    "Antrag": "+",
                    "Anträge": derivative_state
                })
                states, _ = self.reconcile(
                    {"Antrag", "Anträge"},
                    family_plan=self.family_plan({"Antrag", "Anträge"})
                )
                self.assertEqual(states["Anträge"], derivative_state)

    def test_new_derivative_immediately_inherits_representative_state(self):
        for representative_state, expected_derivative in (("+", "+"), ("?+", "-")):
            with self.subTest(representative_state=representative_state):
                self.write_entries({"Antrag": representative_state})
                states, _ = self.reconcile(
                    {"Antrag", "Anträgen"},
                    family_plan=self.family_plan({"Antrag", "Anträgen"})
                )
                self.assertEqual(states["Anträgen"], expected_derivative)

    def test_absent_unlocked_is_removed_and_absent_lock_is_preserved(self):
        self.write_entries({
            "Antrag": "+",
            "Anträge": "*+",
            "Anträgen": "*-"
        })
        states, _ = self.reconcile(
            set(), family_plan=self.family_plan(set())
        )
        self.assertEqual(states, {"Anträge": "*+", "Anträgen": "*-"})

    def test_deleted_observed_unlocked_candidate_is_restored(self):
        self.write_entries({"Bestehend": "-"})
        states, _ = self.reconcile({"Bestehend", "Neuwort"})
        self.assertEqual(states["Neuwort"], "?+")

    def test_disappearing_representative_reopens_surviving_derivative(self):
        self.write_entries({"Antrag": "+", "Anträge": "+"})
        states, _ = self.reconcile(
            {"Anträge"},
            family_plan=self.family_plan({"Anträge"})
        )
        self.assertEqual(states, {"Anträge": "?-"})

    def test_disappearing_representative_preserves_locked_derivative(self):
        self.write_entries({"Antrag": "+", "Anträge": "*+"})
        states, _ = self.reconcile(
            {"Anträge"},
            family_plan=self.family_plan({"Anträge"})
        )
        self.assertEqual(states, {"Anträge": "*+"})

    def test_disappearing_derivative_does_not_reopen_representative(self):
        self.write_entries({"Antrag": "+", "Anträge": "+"})
        states, _ = self.reconcile(
            {"Antrag"},
            family_plan=self.family_plan({"Antrag"})
        )
        self.assertEqual(states, {"Antrag": "+"})

    def test_disappearing_representative_reopens_current_surviving_family(self):
        self.write_entries({
            "Antrag": "+",
            "Anträge": "+",
            "Anträgen": "+"
        })
        states, _ = self.reconcile(
            {"Anträge", "Anträgen"},
            family_plan=self.family_plan({"Anträge", "Anträgen"})
        )
        self.assertEqual(states, {"Anträge": "?-", "Anträgen": "-"})

    def test_case_family_propagates_without_absorbing_compounds(self):
        self.write_entries({
            "Airbnb": "+",
            "AirBnB": "-",
            "Werbungskosten": "+"
        })
        candidate_evidence = {
            "Airbnb": evidence(noun=1, lemmas={"Airbnb": 1}),
            "AirBnB": evidence(noun=1, lemmas={"AirBnB": 1}),
            "Werbungskosten": evidence(
                noun=1,
                lemmas={"Werbungskosten": 1}
            )
        }
        plan = plan_initial_noun_family_states(
            candidate_evidence,
            candidate_evidence
        )
        states, _ = self.reconcile(candidate_evidence, family_plan=plan)
        self.assertEqual(states["AirBnB"], "+")
        self.assertEqual(states["Werbungskosten"], "+")

    def test_candidate_remains_when_still_observed_elsewhere(self):
        self.write_entries({"Antrag": "+"})
        states, _ = self.reconcile({"Antrag"})
        self.assertEqual(states, {"Antrag": "+"})

    def test_repeated_reconciliation_is_deterministic(self):
        self.write_entries({"Antrag": "+", "Anträge": "-"})
        plan = self.family_plan({"Antrag", "Anträge", "Anträgen"})
        first, _ = self.reconcile(
            {"Antrag", "Anträge", "Anträgen"},
            family_plan=plan
        )
        first_text = self.ledger.read_text(encoding="utf-8")
        second, _ = self.reconcile(
            {"Antrag", "Anträge", "Anträgen"},
            family_plan=plan
        )
        self.assertEqual(second, first)
        self.assertEqual(self.ledger.read_text(encoding="utf-8"), first_text)

    def test_locked_positive_independent_candidate_becomes_topic(self):
        entries = {"verfahren": ("*+", "REVIEWED")}
        with patch.object(
            chronify,
            "TOPICS_FILE",
            str(Path(self.temporary_directory.name) / "topics.json")
        ):
            self.assertEqual(
                chronify.update_topics(
                    entries,
                    {"families": []},
                    {"verfahren"}
                ),
                {"verfahren": ["verfahren"]}
            )

    def test_absent_locked_positive_representative_propagates_positive(self):
        self.write_entries({
            "Antrag": "*+",
            "Anträge": "+",
            "Anträgen": "+"
        })
        plan = self.locked_family_plan(
            {"Anträge", "Anträgen"},
            {"Antrag"}
        )
        states, review_required = self.reconcile(
            {"Anträge", "Anträgen"},
            family_plan=plan
        )
        self.assertEqual(states, {
            "Antrag": "*+",
            "Anträge": "+",
            "Anträgen": "+"
        })
        self.assertFalse(review_required)

    def test_absent_locked_negative_representative_respects_derivative_lock(self):
        self.write_entries({
            "Antrag": "*-",
            "Anträge": "+",
            "Anträgen": "*+"
        })
        plan = self.locked_family_plan(
            {"Anträge", "Anträgen"},
            {"Antrag", "Anträgen"},
            present={"Anträgen"}
        )
        states, review_required = self.reconcile(
            {"Anträge", "Anträgen"},
            family_plan=plan
        )
        self.assertEqual(states, {
            "Antrag": "*-",
            "Anträge": "-",
            "Anträgen": "*+"
        })
        self.assertFalse(review_required)

    def test_locked_representative_reappearance_uses_normal_propagation(self):
        self.write_entries({"Antrag": "*+", "Anträge": "-"})
        plan = self.locked_family_plan(
            {"Antrag", "Anträge"},
            {"Antrag"},
            present={"Antrag"}
        )
        states, _ = self.reconcile(
            {"Antrag", "Anträge"},
            family_plan=plan
        )
        self.assertEqual(states, {"Antrag": "*+", "Anträge": "+"})

    def test_absent_locked_family_reconciliation_is_idempotent(self):
        self.write_entries({"Antrag": "*+", "Anträge": "-"})
        plan = self.locked_family_plan({"Anträge"}, {"Antrag"})
        first, first_review_required = self.reconcile(
            {"Anträge"},
            family_plan=plan
        )
        first_text = self.ledger.read_text(encoding="utf-8")
        second, second_review_required = self.reconcile(
            {"Anträge"},
            family_plan=plan
        )
        self.assertEqual(second, first)
        self.assertEqual(self.ledger.read_text(encoding="utf-8"), first_text)
        self.assertFalse(first_review_required)
        self.assertFalse(second_review_required)

    def test_present_lock_supports_absent_locked_representative(self):
        self.write_entries({"Antrag": "*+", "Anträge": "*+"})
        candidate_evidence = {
            "Antrag": evidence(),
            "Anträge": evidence(noun=1, lemmas={"Antrag": 1})
        }
        plan = plan_initial_noun_family_states(
            set(),
            candidate_evidence,
            locked_candidates={"Antrag", "Anträge"},
            corpus_present_candidates={"Anträge"}
        )
        entries, review_required = chronify.update_topic_candidate_ledger(
            set(),
            set(),
            family_plan=plan
        )
        self.assertEqual(entries, {
            "Antrag": ("*+", "REVIEWED"),
            "Anträge": ("*+", "REVIEWED")
        })
        self.assertFalse(review_required)

    def test_new_independent_candidates_require_review(self):
        cases = [
            ({"Neuwort"}, set(), "?+"),
            (set(), {"Fehlerwort"}, "?-")
        ]
        for accepted, rejected, expected_prefix in cases:
            with self.subTest(expected_prefix=expected_prefix):
                self.write_entries({"Gesperrt": "*+"})
                states, review_required = self.reconcile(
                    accepted,
                    rejected
                )
                word = next(iter(accepted | rejected))
                self.assertEqual(states[word], expected_prefix)
                self.assertTrue(review_required)

    def test_existing_provisional_candidates_do_not_require_review(self):
        for prefix in ("?+", "?-"):
            with self.subTest(prefix=prefix):
                self.write_entries({"Foo": prefix})
                states, review_required = self.reconcile({"Foo"})
                self.assertEqual(states["Foo"], prefix)
                self.assertFalse(review_required)

    def test_existing_provisional_sign_change_does_not_require_review(self):
        self.write_entries({"Antrag": "+", "Anträge": "?+"})
        states, review_required = self.reconcile(
            {"Anträge"},
            family_plan=self.family_plan({"Anträge"})
        )
        self.assertEqual(states["Anträge"], "?-")
        self.assertFalse(review_required)

        self.write_entries({"Foo": "?-"})
        states, review_required = self.reconcile({"Foo"})
        self.assertEqual(states["Foo"], "?-")
        self.assertFalse(review_required)

    def test_new_family_derivatives_settled_by_propagation_need_no_review(self):
        cases = (("+", "+"), ("?+", "-"))
        for representative_prefix, derivative_prefix in cases:
            with self.subTest(representative_prefix=representative_prefix):
                self.write_entries({"Antrag": representative_prefix})
                states, review_required = self.reconcile(
                    {"Antrag", "Anträgen"},
                    family_plan=self.family_plan({"Antrag", "Anträgen"})
                )
                self.assertEqual(states["Anträgen"], derivative_prefix)
                self.assertFalse(review_required)

    def test_disappearing_settled_representative_requires_review(self):
        self.write_entries({"Antrag": "+", "Anträge": "+"})
        states, review_required = self.reconcile(
            {"Anträge"},
            family_plan=self.family_plan({"Anträge"})
        )
        self.assertEqual(states["Anträge"], "?-")
        self.assertTrue(review_required)

    def test_old_provisional_membership_does_not_warn_repeatedly(self):
        self.write_entries({"Foo": "?+", "Bar": "?-"})
        _, first_review_required = self.reconcile({"Foo", "Bar"})
        _, second_review_required = self.reconcile({"Foo", "Bar"})
        self.assertFalse(first_review_required)
        self.assertFalse(second_review_required)

    def test_disappearing_provisional_candidate_does_not_require_review(self):
        self.write_entries({"Foo": "?+"})
        states, review_required = self.reconcile(set())
        self.assertNotIn("Foo", states)
        self.assertFalse(review_required)

    def test_locked_rows_do_not_require_review(self):
        self.write_entries({"Positiv": "*+", "Negativ": "*-"})
        _, review_required = self.reconcile(set())
        self.assertFalse(review_required)

    def test_new_review_obligation_warns_only_on_first_run(self):
        self.write_entries({"Bestehend": "+"})
        _, first_review_required = self.reconcile(
            {"Bestehend", "Neuwort"}
        )
        _, second_review_required = self.reconcile(
            {"Bestehend", "Neuwort"}
        )
        self.assertTrue(first_review_required)
        self.assertFalse(second_review_required)

    def test_normalization_precedes_review_baseline(self):
        cases = [
            ("?+", "REVIEWED", "TO REVIEW"),
            ("+", "TO REVIEW", "REVIEWED")
        ]
        for prefix, initial_section, final_section in cases:
            with self.subTest(prefix=prefix):
                self.write_ledger_entries({
                    "Foo": (prefix, initial_section)
                })
                entries, review_required = (
                    chronify.update_topic_candidate_ledger(
                        {"Foo"},
                        set()
                    )
                )
                self.assertEqual(entries["Foo"], (prefix, final_section))
                self.assertFalse(review_required)


if __name__ == "__main__":
    unittest.main()
