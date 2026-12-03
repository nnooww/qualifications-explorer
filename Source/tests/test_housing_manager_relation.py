"""Broader credentials and related public exams must remain distinct."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server
from search_index import search_matches


class RelatedNationalExamTests(unittest.TestCase):
    def test_search_leads_to_related_exam_without_relabeling_credential(self) -> None:
        cases = (
            ("주택관리사", "NP:주택관리사", "QN:S:9744", "주택관리사보", "2027-06-26"),
            ("박물관·미술관학예사", "NP:박물관·미술관학예사",
             "QN:S:9659", "박물관및미술관준학예사", "2027-11-13"),
            ("한국어교원", "NP:한국어교원", "QN:S:9660",
             "한국어교육능력검정시험", "2027-08-14"),
        )
        with server.connect() as connection:
            for query, credential_id, exam_id, exam_name, exam_day in cases:
                with self.subTest(query=query):
                    matches = search_matches(connection, query)
                    self.assertEqual([match["id"] for match in matches[:2]],
                                     [exam_id, credential_id])
                    self.assertEqual(matches[0]["matched_alias_kind"], "related_qualification")

                    credential = server.qualification_detail(connection, credential_id)["qualification"]
                    exam = server.qualification_detail(connection, exam_id)["qualification"]
                    self.assertEqual(credential["schedule_lookup"]["related_qualification_id"], exam_id)
                    self.assertIsNone(credential["next_exam_start"])
                    self.assertEqual(exam["name"], exam_name)
                    self.assertEqual(exam["next_exam_start"], exam_day)


if __name__ == "__main__":
    unittest.main()
