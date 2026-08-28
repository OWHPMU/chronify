import unittest

from noun_families import analyze_candidate_forms, detect_noun_families


class NounFamilyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words = {
            "Vater", "vater", "Vaters",
            "Abzug", "Abzugs",
            "Abrechnung", "Abrechnungen", "Abrechnungsbelege",
            "Abrechnungszeitraum", "Abrechnungsfehler",
            "Veranlagungszeitraum", "Veranlagungszeiträume",
            "abschließend", "abschließende", "abschließenden",
            "Abschließende", "verbleiben", "verbleibenden",
            "Aachen", "Aachener", "EURBeiträge", "Beiträge",
            "feeCleaning", "Cleaning", "abgezo", "abgezogen",
            "exisJeren", "existieren"
        }
        cls.analyses = analyze_candidate_forms(cls.words)
        cls.families = detect_noun_families(cls.words, cls.analyses)

    def family_for(self, word):
        for family in self.families:
            if word in family["members"]:
                return family
        return None

    def assert_family(self, representative, members, reasons=None):
        family = self.family_for(representative)
        self.assertIsNotNone(family)
        self.assertEqual(family["representative"], representative)
        self.assertEqual(set(family["members"]), set(members))
        if reasons is not None:
            self.assertEqual(family["reasons"], set(reasons))

    def assert_separate(self, *words):
        family_ids = [
            id(family) if family is not None else None
            for family in (self.family_for(word) for word in words)
        ]
        non_null_ids = [family_id for family_id in family_ids if family_id]
        self.assertEqual(len(non_null_ids), len(set(non_null_ids)))

    def test_capitalization_and_inflection_are_transitive(self):
        self.assert_family(
            "Vater", {"Vater", "vater", "Vaters"}, {"CASE", "LEMMA"}
        )

    def test_capitalization_only(self):
        analyses = {
            word: self.analyses[word]
            for word in {"Vater", "vater"}
        }
        families = detect_noun_families(analyses, analyses)
        self.assertEqual(len(families), 1)
        self.assertEqual(families[0]["representative"], "Vater")
        self.assertEqual(families[0]["reasons"], {"CASE"})

    def test_ordinary_noun_inflections(self):
        self.assert_family("Abzug", {"Abzug", "Abzugs"}, {"LEMMA"})
        self.assert_family(
            "Abrechnung", {"Abrechnung", "Abrechnungen"}, {"LEMMA"}
        )
        self.assert_family(
            "Veranlagungszeitraum",
            {"Veranlagungszeitraum", "Veranlagungszeiträume"},
            {"LEMMA"}
        )

    def test_out_of_scope_forms_remain_separate(self):
        self.assert_separate("abschließend", "abschließende", "abschließenden")
        self.assert_separate("verbleiben", "verbleibenden")
        nominalization_members = {
            "abschließend", "abschließende", "abschließenden", "Abschließende"
        }
        self.assertFalse(
            any(
                set(family["members"]) == nominalization_members
                for family in self.families
            )
        )

    def test_compounds_and_approximate_matches_remain_separate(self):
        self.assert_separate("Abrechnung", "Abrechnungsbelege")
        self.assert_separate(
            "Abrechnung", "Abrechnungszeitraum", "Abrechnungsfehler"
        )
        self.assert_separate("Aachen", "Aachener")
        self.assert_separate("EURBeiträge", "Beiträge")
        self.assert_separate("feeCleaning", "Cleaning")
        self.assert_separate("abgezo", "abgezogen")
        self.assert_separate("exisJeren", "existieren")


class TeekesselchenTests(unittest.TestCase):
    def test_known_semantic_risks_group_by_noun_lemma(self):
        groups = [
            {"Bank", "Bänke", "Banken"},
            {"Band", "Bände", "Bänder"},
            {"Gehalt", "Gehälter", "Gehalte"},
            {"Schild", "Schilder", "Schilde"},
            {"Strauß", "Sträuße", "Strauße"},
            {"Ton", "Töne", "Tone"}
        ]
        words = set().union(*groups)
        analyses = analyze_candidate_forms(words)
        families = detect_noun_families(words, analyses)
        member_sets = {frozenset(family["members"]) for family in families}
        for group in groups:
            self.assertIn(frozenset(group), member_sets)


class RepresentativeTests(unittest.TestCase):
    def test_case_variant_uses_natural_capitalization_over_all_caps_lemma(self):
        analyses = {
            "KINDER": {"upos": "NOUN", "lemma": "KINDER"},
            "Kinder": {"upos": "NOUN", "lemma": "Kind"},
            "Kindern": {"upos": "NOUN", "lemma": "Kind"}
        }
        families = detect_noun_families(analyses, analyses)
        self.assertEqual(families[0]["representative"], "Kinder")


if __name__ == "__main__":
    unittest.main()
