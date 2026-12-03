"""Guard the reviewed non-Q-Net dates against PDF or mapping drift."""

import sqlite3
import sys
import unittest
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_2027_non_qnet_events import (
    DB, KCA, KDATA, KORCHAM, PDF, build_events, entries, validate_pdf,
)
from build_2027_pdf_events import source_document


class NonQnet2027Tests(unittest.TestCase):
    def test_pinned_official_pdf_and_exact_catalog_matches(self):
        source = source_document()
        with fitz.open(PDF) as document:
            validate_pdf(document)
        with sqlite3.connect(DB) as connection:
            events, report = build_events(connection, source)
        self.assertEqual(len(events), 126)
        self.assertEqual(report["qualification_count"], 38)
        self.assertEqual(len({event["source_record_id"] for event in events}), 126)
        self.assertTrue(all(event["source_record_url"].startswith(
            source["download_url"] + "#page=") for event in events))
        self.assertTrue(all(event["qualification_id"] for event in events))

    def test_official_windows_and_ambiguous_result_are_kept_distinct(self):
        rows = entries()
        def row(issuer, name, round_no, phase, kind="정기검정"):
            matches = [item for item in rows if
                       (item["institution"], item["name"], item["round"],
                        item["phase"], item["kind"]) ==
                       (issuer, name, round_no, phase, kind)]
            self.assertEqual(len(matches), 1)
            return matches[0]

        self.assertEqual(row(KORCHAM, "한글속기1급", 1, "practical")
                         ["exam_start"], "2027-03-27")
        self.assertEqual(row(KCA, "정보통신기사", 1, "written")
                         ["exam_start"], "2027-02-10")
        self.assertEqual(row(KCA, "정보통신기사", 1, "written")
                         ["exam_end"], "2027-03-05")
        self.assertEqual(row(KCA, "전파전자통신기능사", 1, "written", "수시검정")
                         ["exam_start"], "2027-08-13")
        self.assertIsNone(row(KDATA, "빅데이터분석기사", 14, "practical")
                          ["result_date"])
        self.assertFalse(any(item["round"] == 3 and item["institution"] == KCA
                             for item in rows))


if __name__ == "__main__":
    unittest.main()
