import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import chronify
from noun_families import plan_initial_noun_family_states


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


if __name__ == "__main__":
    unittest.main()
