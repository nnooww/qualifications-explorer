"""Guard 2027 Q-Net source-to-catalog links that differ in official naming."""

import sqlite3
import sys
import unittest
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))

import build_2027_pdf_events as functionary
import build_2027_other_grades as other
from import_qnet_patent_2027 import build_events as patent_events, official_schedule
from search_index import former_names, search_matches


class QNetMissedLinks2027Tests(unittest.TestCase):
    def test_reviewed_moel_subject_names_resolve_to_current_catalog(self):
        source = functionary.source_document()
        with fitz.open(functionary.PDF) as pdf, sqlite3.connect(functionary.DB) as db:
            basic, basic_audit = functionary.build_events(
                functionary.parse_functionary_subjects(pdf),
                functionary.parse_functionary_dates(pdf),
                functionary.catalog_index(db), source,
            )
            articles, article_audit = other.build_events(
                other.subjects(pdf), other.schedule_dates(pdf),
                other.catalog_index(db), source,
            )

        self.assertEqual(len(basic), 655)
        self.assertEqual(len(articles), 890)
        names = {
            "보석감정": "NT:기능사:보석감정사",
            "염색(날염)": "NT:기능사:염색기능사(날염)",
            "염색(침염)": "NT:기능사:염색기능사(침염)",
            "신재생에너지발전설비(태양광)": "NT:기능사:신재생에너지발전설비기능사(태양광)",
            "이용": "NT:기능사:이용사",
            "항공전기‧전자정비": "NT:기능사:항공전기·전자정비기능사",
        }
        for source_name, identifier in names.items():
            rows = [row for row in basic_audit if row["name"] == source_name]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["qualification_ids"], [identifier])
            self.assertEqual(rows[0]["status"], "matched")
            self.assertTrue(any(event["qualification_id"] == identifier and
                                event["qualification_name"] == identifier.rsplit(":", 1)[1] and
                                event["exam_start"].startswith("2027-")
                                for event in basic))
        for identifier, rounds in (
            ("NT:기능사:신재생에너지발전설비기능사(태양광)", {2, 3, 4}),
            ("NT:기능사:이용사", {1, 2, 3, 4}),
            ("NT:기능사:항공전기·전자정비기능사", {2, 4}),
        ):
            linked = [event for event in basic if event["qualification_id"] == identifier]
            self.assertEqual(len(linked), len(rounds) * 2)
            self.assertEqual({int(event["round_label"].split("기능사 ")[1][0])
                              for event in linked}, rounds)
            self.assertEqual({event["phase"] for event in linked},
                             {"written", "practical"})
        article_rows = [row for row in article_audit
                        if row["name"] == "기상기후" and row["column"] == "기사"]
        self.assertEqual(len(article_rows), 1)
        self.assertEqual(article_rows[0]["status"], "matched")
        self.assertEqual(article_rows[0]["candidate_matches"],
                         [("NT:기사:기상기사", "기상기사", "기사")])
        weather = [event for event in articles
                   if event["qualification_id"] == "NT:기사:기상기사"]
        self.assertEqual(len(weather), 4)  # 1st and 3rd, written and practical
        self.assertEqual(min(event["exam_start"] for event in weather), "2027-02-12")
        forest_rows = [row for row in article_audit
                       if row["name"] == "산림종묘" and row["column"] == "기사"]
        self.assertEqual(len(forest_rows), 1)
        self.assertEqual(forest_rows[0]["candidate_matches"],
                         [("NT:기사:임업종묘기사", "임업종묘기사", "기사")])
        forest = [event for event in articles
                  if event["qualification_id"] == "NT:기사:임업종묘기사"]
        self.assertEqual(len(forest), 2)  # 3rd round, written and practical
        self.assertEqual(forest[0]["exam_start"], "2027-08-13")

    def test_pinned_patent_plan_has_two_exact_stages(self):
        self.assertEqual(official_schedule()[0]["exam_start"], "2027-02-27")
        with sqlite3.connect(functionary.DB) as db:
            events = patent_events(db)
        self.assertEqual([(event["qualification_id"], event["exam_start"],
                           event["exam_end"], event["result_date"])
                          for event in events], [
            ("NP:변리사", "2027-02-27", "2027-02-27", "2027-03-31"),
            ("NP:변리사", "2027-07-30", "2027-07-31", "2027-10-27"),
        ])

    def test_2027_names_search_current_records_without_claiming_former_names(self):
        with sqlite3.connect(functionary.DB) as db:
            for future, current in (
                ("기상기후기사", "NT:기사:기상기사"),
                ("산림종묘기사", "NT:기사:임업종묘기사"),
            ):
                hits = search_matches(db, future, "national_technical")
                self.assertEqual(hits[0]["id"], current)
                self.assertEqual(hits[0]["matched_alias_kind"], "future_name")
                self.assertEqual(former_names(db, current), [])


if __name__ == "__main__":
    unittest.main()
