import copy
import json
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import chronify
from noun_families import plan_initial_noun_family_states


def ledger_entries(states):
    return {
        word: (
            prefix,
            "TO REVIEW" if prefix in {"?+", "?-"} else "REVIEWED"
        )
        for word, prefix in states.items()
    }


def family(representative, members):
    return {
        "representative": representative,
        "members": members,
        "reasons": {"LEMMA"}
    }


def noun_evidence(lemma):
    return {
        "noun": 1,
        "non_noun": 0,
        "compound_fragment": 0,
        "ambiguous": 0,
        "noun_lemmas": Counter({lemma: 1}),
        "examples": {}
    }


class CandidateSpellingValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.ledger = Path(self.temporary_directory.name) / "candidates.txt"

    def write_ledger(self, rows):
        self.ledger.write_text(
            "# ----- TO REVIEW -----\n\n"
            "# ----- REVIEWED -----\n\n"
            + "\n".join(rows)
            + "\n",
            encoding="utf-8"
        )

    def test_reserved_leading_prefixes_are_rejected(self):
        spellings = [
            "- Antrag",
            "*- Antrag",
            "?+ Antrag",
            "?- Antrag",
            "[absent] Antrag",
            "[absent] *- Antrag"
        ]
        for ledger_prefix in ("+", "*+"):
            for spelling in spellings:
                with self.subTest(
                    ledger_prefix=ledger_prefix,
                    spelling=spelling
                ):
                    self.write_ledger([f"{ledger_prefix} {spelling}"])
                    with self.assertRaisesRegex(
                        ValueError,
                        r"line 5.*reserved Topic prefix"
                    ):
                        chronify.load_topic_candidate_ledger(str(self.ledger))

    def test_ledger_metadata_prefixes_remain_valid(self):
        for prefix in chronify.VALID_CANDIDATE_PREFIXES:
            with self.subTest(prefix=prefix):
                self.write_ledger([f"{prefix} Antrag"])
                self.assertEqual(
                    chronify.load_topic_candidate_ledger(str(self.ledger)),
                    {"Antrag": (prefix, "REVIEWED")}
                )

    def test_permitted_spellings_and_embedded_marker_text_are_accepted(self):
        spellings = [
            "C++",
            "§ 35a EStG",
            "Kosten-Nutzen-Analyse",
            "E-Mail",
            "abgerechnet",
            "(Test)",
            "Antrag - Anlage",
            "Text [absent] Antrag",
            "Text ?+ Antrag"
        ]
        self.write_ledger([f"+ {spelling}" for spelling in spellings])
        entries = chronify.load_topic_candidate_ledger(str(self.ledger))
        self.assertEqual(set(entries), set(spellings))

    def test_invalid_ledger_does_not_modify_generated_output(self):
        topics_file = Path(self.temporary_directory.name) / "topics.json"
        topics_file.write_text('{"existing": ["existing"]}\n', encoding="utf-8")
        original = topics_file.read_text(encoding="utf-8")
        self.write_ledger(["*+ - Antrag"])

        with self.assertRaises(ValueError):
            chronify.load_topic_candidate_ledger(str(self.ledger))
        self.assertEqual(topics_file.read_text(encoding="utf-8"), original)

    def test_valid_serialization_round_trip_is_unchanged(self):
        entries = ledger_entries({
            "C++": "+",
            "Antrag - Anlage": "*-",
            "§ 35a EStG": "?+"
        })
        chronify.write_topic_candidate_ledger(str(self.ledger), entries)
        self.assertEqual(
            chronify.load_topic_candidate_ledger(str(self.ledger)),
            entries
        )


class FamilyTopicGenerationTests(unittest.TestCase):
    def build(self, states, families, present=None):
        entries = ledger_entries(states)
        return chronify.build_topics(
            entries,
            {"families": families},
            set(states) if present is None else present
        )

    def test_all_positive_family_generates_one_topic(self):
        members = ["Antrag", "Antrages", "Antrags", "Anträge", "Anträgen"]
        topics = self.build(
            {member: "+" for member in members},
            [family("Antrag", members)]
        )
        self.assertEqual(topics, {"Antrag": members})

    def test_locked_positive_and_negative_derivatives(self):
        members = ["Antrag", "Antrages", "Antrags", "Anträge", "Anträgen"]
        topics = self.build({
            "Antrag": "+",
            "Antrages": "+",
            "Antrags": "+",
            "Anträge": "*+",
            "Anträgen": "*-"
        }, [family("Antrag", members)])
        self.assertEqual(topics, {
            "Antrag": ["Antrag", "Antrages", "Antrags", "Anträge"]
        })

    def test_case_family_members_do_not_generate_singletons(self):
        topics = self.build(
            {"AirBnB": "+", "Airbnb": "+"},
            [family("Airbnb", ["AirBnB", "Airbnb"])]
        )
        self.assertEqual(topics, {"Airbnb": ["AirBnB", "Airbnb"]})

    def test_all_representative_prefix_markers(self):
        cases = [
            ("+", "Antrag", ["Antrag", "Anträge"]),
            ("*+", "Antrag", ["Antrag", "Anträge"]),
            ("-", "- Antrag", ["Anträge"]),
            ("*-", "*- Antrag", ["Anträge"]),
            ("?+", "?+ Antrag", ["Anträge"]),
            ("?-", "?- Antrag", ["Anträge"])
        ]
        for prefix, expected_key, expected_words in cases:
            with self.subTest(prefix=prefix):
                topics = self.build(
                    {"Antrag": prefix, "Anträge": "*+"},
                    [family("Antrag", ["Antrag", "Anträge"])]
                )
                self.assertEqual(topics, {expected_key: expected_words})

    def test_family_without_positive_member_is_omitted(self):
        topics = self.build(
            {"Antrag": "-", "Anträge": "*-"},
            [family("Antrag", ["Antrag", "Anträge"])]
        )
        self.assertEqual(topics, {})

    def test_independent_candidates_use_prefix_eligibility_only(self):
        topics = self.build({
            "Abrechnung": "?+",
            "abgerechnet": "+",
            "Datenschutz": "+",
            "Dokumentation": "-",
            "verfahren": "*+",
            "Prüfung": "*-"
        }, [])
        self.assertEqual(topics, {
            "abgerechnet": ["abgerechnet"],
            "Datenschutz": ["Datenschutz"],
            "verfahren": ["verfahren"]
        })

    def test_absence_markers_for_family_and_independent_topics(self):
        topics = self.build({
            "Antrag": "*+",
            "Anträge": "+",
            "Datenschutz": "*+"
        }, [family("Antrag", ["Antrag", "Anträge"])], present={"Anträge"})
        self.assertEqual(topics, {
            "[absent] Antrag": ["Antrag", "Anträge"],
            "[absent] Datenschutz": ["Datenschutz"]
        })

        negative = self.build(
            {"Antrag": "*-", "Anträge": "*+"},
            [family("Antrag", ["Antrag", "Anträge"])],
            present={"Anträge"}
        )
        self.assertEqual(negative, {
            "[absent] *- Antrag": ["Anträge"]
        })

    def test_presence_marker_is_recomputed_without_changing_decision(self):
        states = {"Antrag": "*+", "Anträge": "+"}
        families = [family("Antrag", ["Antrag", "Anträge"])]
        absent = self.build(states, families, present={"Anträge"})
        present = self.build(states, families, present=set(states))
        self.assertEqual(list(absent), ["[absent] Antrag"])
        self.assertEqual(list(present), ["Antrag"])

    def test_matching_arrays_are_alphabetical(self):
        members = ["airbnb", "Airbnb", "AIRBNB"]
        topics = self.build(
            {member: "+" for member in members},
            [family("Airbnb", members)]
        )
        self.assertEqual(topics["Airbnb"], ["AIRBNB", "Airbnb", "airbnb"])

    def test_generation_is_read_only_and_deterministic(self):
        entries = ledger_entries({"Antrag": "-", "Anträge": "*+"})
        plan = {"families": [family("Antrag", ["Antrag", "Anträge"])]}
        entries_before = copy.deepcopy(entries)
        plan_before = copy.deepcopy(plan)
        first = chronify.build_topics(entries, plan, {"Antrag", "Anträge"})
        second = chronify.build_topics(entries, plan, {"Antrag", "Anträge"})
        self.assertEqual(first, second)
        self.assertEqual(entries, entries_before)
        self.assertEqual(plan, plan_before)

    def test_duplicate_formatted_key_raises(self):
        entries = ledger_entries({
            "Antrag": "-",
            "Anträge": "*+",
            "- Antrag": "+"
        })
        plan = {"families": [family("Antrag", ["Antrag", "Anträge"])]}
        with self.assertRaisesRegex(ValueError, "Duplicate formatted Topic key"):
            chronify.build_topics(entries, plan, set(entries))


class TopicSortingAndTimelineTests(unittest.TestCase):
    def test_all_ten_groups_and_alphabetical_order(self):
        keys = [
            "?- Echo", "[absent] ?- Juliett", "*- Charlie",
            "[absent] Hotel", "Alpha", "?+ Delta", "- Bravo",
            "[absent] ?+ India", "[absent] *- Golf",
            "[absent] - Foxtrot", "alpha", "ALPHA"
        ]
        ordered = sorted(keys, key=chronify.topic_key_sort_key)
        self.assertEqual(ordered, [
            "ALPHA", "Alpha", "alpha", "- Bravo", "*- Charlie",
            "?+ Delta", "?- Echo", "[absent] Hotel",
            "[absent] - Foxtrot", "[absent] *- Golf",
            "[absent] ?+ India", "[absent] ?- Juliett"
        ])

    def test_json_and_timeline_use_identical_topic_order(self):
        entries = ledger_entries({
            "Alpha": "+",
            "Bravo": "-",
            "BravoMatch": "*+",
            "Juliett": "?-",
            "JuliettMatch": "*+"
        })
        plan = {"families": [
            family("Bravo", ["Bravo", "BravoMatch"]),
            family("Juliett", ["Juliett", "JuliettMatch"])
        ]}
        present = {"Alpha", "Bravo", "BravoMatch", "JuliettMatch"}
        text = "JuliettMatch Alpha BravoMatch"

        with TemporaryDirectory() as temporary_directory:
            topics_file = Path(temporary_directory) / "topics.json"
            with patch.object(chronify, "TOPICS_FILE", str(topics_file)):
                topics = chronify.update_topics(entries, plan, present)
            loaded_topics = json.loads(topics_file.read_text(encoding="utf-8"))

        self.assertEqual(list(loaded_topics), list(topics))
        self.assertEqual(
            chronify.detect_topics(text, topics).split("; "),
            list(loaded_topics)
        )

    def test_absent_representative_matches_through_positive_derivative(self):
        topics = {"[absent] Antrag": ["Antrag", "Anträge"]}
        self.assertEqual(
            chronify.detect_topics("Die Anträge wurden eingereicht.", topics),
            "[absent] Antrag"
        )
        self.assertEqual(chronify.detect_topics("Keine Treffer.", topics), "")

    def test_marked_representative_is_not_implicitly_matched(self):
        topics = {"?+ Antrag": ["Anträge"]}
        self.assertEqual(chronify.detect_topics("Der Antrag.", topics), "")
        self.assertEqual(
            chronify.detect_topics("Die Anträge.", topics),
            "?+ Antrag"
        )


class ReconciliationTopicIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.ledger = Path(self.temporary_directory.name) / "candidates.txt"
        self.patch = patch.object(
            chronify,
            "TOPIC_CANDIDATES_FILE",
            str(self.ledger)
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def write_entries(self, states):
        chronify.write_topic_candidate_ledger(
            str(self.ledger),
            ledger_entries(states)
        )

    def plan(self, observed):
        evidence = {
            word: noun_evidence("Antrag")
            for word in observed
        }
        return plan_initial_noun_family_states(observed, evidence)

    def test_disappearing_unlocked_representative_yields_no_topic(self):
        self.write_entries({"Antrag": "+", "Anträge": "+"})
        plan = self.plan({"Anträge"})
        entries, _ = chronify.update_topic_candidate_ledger(
            {"Anträge"}, set(), family_plan=plan
        )
        self.assertEqual(entries, {"Anträge": ("?-", "TO REVIEW")})
        self.assertEqual(
            chronify.build_topics(entries, plan, {"Anträge"}),
            {}
        )

    def test_locked_positive_survivor_becomes_independent_topic(self):
        self.write_entries({"Antrag": "+", "Anträge": "*+"})
        plan = self.plan({"Anträge"})
        entries, _ = chronify.update_topic_candidate_ledger(
            {"Anträge"}, set(), family_plan=plan
        )
        self.assertEqual(
            chronify.build_topics(entries, plan, {"Anträge"}),
            {"Anträge": ["Anträge"]}
        )

    def test_reappearing_representative_uses_pending_family_key(self):
        self.write_entries({"Anträge": "*+"})
        plan = self.plan({"Antrag", "Anträge"})
        entries, _ = chronify.update_topic_candidate_ledger(
            {"Antrag", "Anträge"}, set(), family_plan=plan
        )
        self.assertEqual(entries["Antrag"], ("?+", "TO REVIEW"))
        self.assertEqual(
            chronify.build_topics(entries, plan, {"Antrag", "Anträge"}),
            {"?+ Antrag": ["Anträge"]}
        )

    def test_cached_positive_without_searchable_text_is_marked_absent(self):
        entries = ledger_entries({"CachedCandidate": "+"})
        self.assertEqual(
            chronify.build_topics(entries, {"families": []}, set()),
            {"[absent] CachedCandidate": ["CachedCandidate"]}
        )


if __name__ == "__main__":
    unittest.main()
