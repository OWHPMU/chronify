import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import chronify
from noun_families import analyze_contextual_evidence


class EmptyDocument:
    sentences = []


def empty_nlp(text):
    return EmptyDocument()


def sources(count):
    return [
        {
            "source_type": "EML",
            "source": f"synthetic-{index}.eml",
            "text": "Kein Treffer"
        }
        for index in range(count)
    ]


class ContextualProgressTests(unittest.TestCase):
    def capture(self, source_count, report_progress):
        output = io.StringIO()
        with redirect_stdout(output):
            result = analyze_contextual_evidence(
                {"Antrag"},
                sources(source_count),
                nlp=empty_nlp,
                report_progress=report_progress
            )
        return result, output.getvalue()

    def test_contextual_analysis_is_silent_by_default(self):
        result, output = self.capture(11, report_progress=False)
        self.assertEqual(output, "")
        self.assertEqual(result["Antrag"]["noun"], 0)

    def test_silent_contextual_analysis_still_accepts_an_iterable(self):
        source_iterator = iter(sources(2))
        output = io.StringIO()
        with redirect_stdout(output):
            result = analyze_contextual_evidence(
                {"Antrag"},
                source_iterator,
                nlp=empty_nlp
            )
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(result["Antrag"]["noun"], 0)

    def test_empty_contextual_collection(self):
        _, output = self.capture(0, report_progress=True)
        self.assertEqual(
            output,
            "Analysiere linguistische Zusammenhänge ...\n"
            "  0/0 – fertig.\n\n"
        )

    def test_contextual_counter_boundaries(self):
        cases = [
            (5, ["  5/5 – fertig."]),
            (10, ["  10/10 – fertig."]),
            (20, ["  10/20", "  20/20 – fertig."]),
            (21, ["  10/21", "  20/21", "  21/21 – fertig."])
        ]
        for count, expected_counters in cases:
            with self.subTest(count=count):
                _, output = self.capture(count, report_progress=True)
                lines = output.splitlines()
                self.assertEqual(lines[1:-1], expected_counters)
                self.assertEqual(lines[-1], "")
                self.assertEqual(output.count("– fertig."), 1)

    def test_progress_does_not_change_contextual_result(self):
        silent, _ = self.capture(11, report_progress=False)
        reported, _ = self.capture(11, report_progress=True)
        self.assertEqual(reported, silent)

    def test_unhandled_contextual_error_has_no_completion(self):
        def failing_nlp(text):
            raise RuntimeError("synthetic failure")

        output = io.StringIO()
        with self.assertRaises(RuntimeError), redirect_stdout(output):
            analyze_contextual_evidence(
                {"Antrag"},
                sources(1),
                nlp=failing_nlp,
                report_progress=True
            )
        self.assertNotIn("fertig", output.getvalue())


class EmailProgressTests(unittest.TestCase):
    def collect_with_read_errors(self, count, exception=OSError):
        eml_files = [Path(f"synthetic-{index}.eml") for index in range(count)]
        output = io.StringIO()
        with (
            patch.object(chronify, "build_physical_pdf_index", return_value={}),
            patch.object(chronify, "load_analysis_cache", return_value={}),
            patch.object(Path, "rglob", return_value=eml_files),
            patch("builtins.open", side_effect=exception("synthetic failure")),
            redirect_stdout(output)
        ):
            result = chronify.collect_emails(family_sources=[])
        return result, output.getvalue()

    def test_empty_email_collection(self):
        result, output = self.collect_with_read_errors(0)
        self.assertEqual(result[:2], ([], []))
        self.assertIn("Lese E-Mails und Anhänge ...\n", output)
        self.assertIn("  0/0 – fertig.\n", output)
        self.assertIn(
            "Indiziere PDF-Dateien ...\n\n"
            "Lese E-Mails und Anhänge ...\n",
            output
        )
        self.assertTrue(output.endswith("  0/0 – fertig.\n\n"))
        self.assertEqual(output.count("– fertig."), 1)

    def test_email_counter_boundaries_and_handled_errors(self):
        cases = [
            (5, ["  5/5 – fertig."]),
            (10, ["  10/10 – fertig."]),
            (20, ["  10/20", "  20/20 – fertig."]),
            (21, ["  10/21", "  20/21", "  21/21 – fertig."])
        ]
        for count, expected_counters in cases:
            with self.subTest(count=count):
                _, output = self.collect_with_read_errors(count)
                counter_lines = [
                    line
                    for line in output.splitlines()
                    if line.startswith("  ") and "/" in line
                ]
                self.assertEqual(counter_lines, expected_counters)
                self.assertEqual(output.count("– fertig."), 1)
                self.assertEqual(
                    output.count("FEHLER BEIM EINLESEN"),
                    count
                )

    def test_existing_error_output_remains_visible_with_progress(self):
        _, output = self.collect_with_read_errors(10)
        self.assertIn("FEHLER BEIM EINLESEN", output)
        self.assertIn("synthetic failure", output)
        self.assertIn("  10/10 – fertig.", output)

    def test_unhandled_email_error_has_no_completion(self):
        eml_files = [Path("synthetic.eml")]
        output = io.StringIO()
        with (
            patch.object(chronify, "build_physical_pdf_index", return_value={}),
            patch.object(chronify, "load_analysis_cache", return_value={}),
            patch.object(Path, "rglob", return_value=eml_files),
            patch("builtins.open", side_effect=KeyboardInterrupt()),
            self.assertRaises(KeyboardInterrupt),
            redirect_stdout(output)
        ):
            chronify.collect_emails(family_sources=[])
        self.assertNotIn("fertig", output.getvalue())


if __name__ == "__main__":
    unittest.main()
