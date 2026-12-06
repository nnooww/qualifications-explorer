"""Official holder-count and staging-import checks for 통신사 on-demand oral exams."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import import_maritime_radio_operator_2026_20261206_agent as importer  # noqa: E402


class MaritimeRadioOperatorChecks(unittest.TestCase):
    def test_official_holder_count_and_exact_four_oral_rounds(self):
        evidence = importer.validate_sources()
        self.assertEqual(evidence["holders"], 18441)
        self.assertGreater(evidence["holders"], 1000)
        self.assertEqual(evidence["pdf_page_one_based"], 513)
        events = importer.build_events()
        self.assertEqual(len(events), 4)
        self.assertEqual([e["exam_start"] for e in events], [
            "2026-01-24", "2026-04-18", "2026-07-25", "2026-10-10"
        ])
        self.assertTrue(all(e["qualification_id"] == importer.QID for e in events))
        self.assertTrue(all(e["phase"] == "practical_or_oral" for e in events))
        self.assertTrue(all(e["result_date"] for e in events))

    def test_extracted_holder_page_matches_official_pdf(self):
        try:
            import fitz
        except ImportError:
            self.skipTest("PyMuPDF unavailable; source hashes checked in validate_sources")
        pdf = fitz.open(stream=importer.snapshot(importer.PDF_FILE), filetype="pdf")
        self.assertEqual(pdf[512].get_text().replace("\r\n", "\n"),
                         importer.snapshot(importer.PDF_PAGE_FILE).decode("utf-8").replace("\r\n", "\n"))

    def test_staging_import_is_idempotent(self):
        live = sqlite3.connect(ROOT / "catalog.sqlite3")
        stage = sqlite3.connect(":memory:")
        try:
            for table in ("source_dataset", "qualification", "exam_event"):
                schema = live.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()[0]
                stage.execute(schema)
            qualification = live.execute(
                "SELECT * FROM qualification WHERE id=?", (importer.QID,)
            ).fetchone()
            self.assertIsNotNone(qualification)
            source_id = live.execute(
                "SELECT source_id FROM qualification WHERE id=?", (importer.QID,)
            ).fetchone()[0]
            source = live.execute("SELECT * FROM source_dataset WHERE id=?", (source_id,)).fetchone()
            self.assertIsNotNone(source)
            stage.execute(f"INSERT INTO source_dataset VALUES ({','.join('?' for _ in source)})", source)
            stage.execute(
                f"INSERT INTO qualification VALUES ({','.join('?' for _ in qualification)})", qualification
            )
            events = importer.build_events()
            first = importer.import_events(stage, events)
            again = importer.import_events(stage, events)
            self.assertEqual(first["after"], 4)
            self.assertEqual(again["after"], 4)
            self.assertEqual(again["replaced"], 4)
            self.assertEqual(stage.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            stage.close()
            live.close()


if __name__ == "__main__":
    unittest.main()
