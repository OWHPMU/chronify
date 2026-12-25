import unittest
from collections import Counter

import chronify
from noun_families import (
    find_searchable_candidates,
    plan_initial_noun_family_states
)
from text_matching import contains_literal_word


def evidence(noun=0, non_noun=0, lemmas=None):
    return {
        "noun": noun,
        "non_noun": non_noun,
        "compound_fragment": 0,
        "ambiguous": 0,
        "noun_lemmas": Counter(lemmas or {}),
        "examples": {}
    }


class LiteralWholeWordMatchingTests(unittest.TestCase):
    def test_kosten_boundary_examples(self):
        matching = [
            "Kosten",
            "Die Kosten wurden berücksichtigt.",
            "(Kosten)",
            "Kosten:",
            "„Kosten“",
            "Kosten-Nutzen-Analyse",
            "Kosten/Nutzen"
        ]
        not_matching = [
            "kosten",
            "Werbungskosten",
            "Reisekosten",
            "Kostenabrechnung",
            "Kosten2022",
            "Kosten_2022"
        ]

        for text in matching:
            with self.subTest(text=text):
                self.assertTrue(contains_literal_word(text, "Kosten"))
        for text in not_matching:
            with self.subTest(text=text):
                self.assertFalse(contains_literal_word(text, "Kosten"))

    def test_inflection_and_case_are_not_implicit_matches(self):
        cases = [
            ("Antrag", "Antrages", False),
            ("Antrag", "Anträge", False),
            ("Antrag", "Der Antrag wurde gestellt.", True),
            ("Airbnb", "AirBnB", False),
            ("Airbnb", "AIRBNB", False),
            ("Airbnb", "Airbnb", True),
            ("AirBnB", "AirBnB", True)
        ]
        for spelling, text, expected in cases:
            with self.subTest(spelling=spelling, text=text):
                self.assertEqual(
                    contains_literal_word(text, spelling),
                    expected
                )

    def test_unicode_word_boundaries_include_umlauts_and_eszett(self):
        self.assertTrue(contains_literal_word("Die Größe stimmt.", "Größe"))
        self.assertFalse(contains_literal_word("Größenangabe", "Größe"))
        self.assertTrue(contains_literal_word("Die Straße.", "Straße"))
        self.assertFalse(contains_literal_word("Straßenname", "Straße"))
        self.assertFalse(contains_literal_word("Strasse", "Straße"))

    def test_regular_expression_metacharacters_are_literal(self):
        cases = [
            ("C++", "C++ ist markiert.", True),
            ("C++", "C ist markiert.", False),
            ("a.b", "Wert a.b gefunden.", True),
            ("a.b", "Wert axb gefunden.", False),
            ("(Test)", "Ein (Test) steht hier.", True)
        ]
        for spelling, text, expected in cases:
            with self.subTest(spelling=spelling, text=text):
                self.assertEqual(
                    contains_literal_word(text, spelling),
                    expected
                )


class TopicMatchingTests(unittest.TestCase):
    def test_compound_topics_remain_independent(self):
        topics = {
            "Kosten": ["Kosten", "kosten"],
            "Kostenabrechnung": ["Kostenabrechnung"],
            "Reisekosten": ["Reisekosten"],
            "Werbungskosten": ["Werbungskosten"]
        }
        text = (
            "Die Reisekosten wurden bei den Werbungskosten berücksichtigt."
        )
        self.assertEqual(
            chronify.detect_topics(text, topics),
            "Reisekosten; Werbungskosten"
        )

    def test_multiple_words_and_occurrences_emit_topic_once(self):
        topics = {"Unterkunft": ["Airbnb", "AirBnB"]}
        text = "Airbnb und AirBnB; Airbnb erneut."
        self.assertEqual(
            chronify.detect_topics(text, topics),
            "Unterkunft"
        )

    def test_topic_key_is_not_implicitly_matched(self):
        topics = {"Kosten": ["Ausgabe"]}
        self.assertEqual(chronify.detect_topics("Kosten", topics), "")
        self.assertEqual(
            chronify.detect_topics("Die Ausgabe.", topics),
            "Kosten"
        )


class SharedConsumerSemanticsTests(unittest.TestCase):
    def test_presence_and_topic_detection_use_identical_matching(self):
        texts = [
            "Kosten",
            "kosten",
            "Werbungskosten",
            "(Kosten)",
            "Kosten_2022",
            "Kosten-Nutzen-Analyse"
        ]
        for text in texts:
            with self.subTest(text=text):
                sources = [{
                    "source_type": "EML",
                    "source": "synthetic.eml",
                    "text": text
                }]
                present = "Kosten" in find_searchable_candidates(
                    {"Kosten"},
                    sources
                )
                topic_found = bool(chronify.detect_topics(
                    text,
                    {"Kosten": ["Kosten"]}
                ))
                self.assertEqual(present, topic_found)

    def test_locked_candidate_can_be_present_without_discovery(self):
        sources = [{
            "source_type": "EML",
            "source": "synthetic.eml",
            "text": "Der Wert wurde exakt abgerechnet."
        }]
        self.assertEqual(
            find_searchable_candidates({"abgerechnet"}, sources),
            {"abgerechnet"}
        )

    def test_inflected_substring_keeps_locked_lemma_absent_and_eligible(self):
        sources = [{
            "source_type": "EML",
            "source": "synthetic.eml",
            "text": "Die Prüfung des Antrages ist abgeschlossen."
        }]
        present_locked = find_searchable_candidates({"Antrag"}, sources)
        self.assertEqual(present_locked, set())

        candidate_evidence = {
            "Antrag": evidence(),
            "Antrages": evidence(noun=1, lemmas={"Antrag": 1})
        }
        plan = plan_initial_noun_family_states(
            {"Antrages"},
            candidate_evidence,
            locked_candidates={"Antrag"},
            corpus_present_candidates=present_locked
        )
        self.assertEqual(plan["families"], [{
            "representative": "Antrag",
            "members": ["Antrag", "Antrages"],
            "reasons": {"LEMMA"}
        }])


if __name__ == "__main__":
    unittest.main()
