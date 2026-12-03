from __future__ import annotations

import sqlite3
import unittest
import zipfile
import gzip

from bs4 import BeautifulSoup

import build_catalog
import enrich_pqi_detail_gaps as gaps


ARCHIVE = gaps.ROOT / "raw" / "private_batch_b_pqi_details_20261125.zip"
MEMBER = "2026-005094.html"
IDENTITY = ("2026-005094", "AI리터러시전문가", "사단법인 나눔고용복지재단")


class PqiDetailGapTests(unittest.TestCase):
    def test_exact_identity_and_official_grade_fields(self):
        with zipfile.ZipFile(ARCHIVE) as archive:
            content = archive.read(MEMBER)
        parsed = gaps.parse_detail(content, *IDENTITY)
        self.assertEqual(parsed["grade"], "1급,2급")
        self.assertEqual(parsed["ministry"], "과학기술정보통신부")
        self.assertEqual([item["grade"] for item in parsed["grade_duties"]], ["1급", "2급"])
        self.assertIsNone(parsed["schedule_cell_text"] or None)
        with self.assertRaises(ValueError):
            gaps.parse_detail(content, IDENTITY[0], "다른 자격", IDENTITY[2])

    def test_blank_duties_do_not_discard_grade_and_homepage(self):
        path = gaps.ROOT / "raw" / "pqi_recent_detail_pages_20261201" / "2011-0484.html.gz"
        if not path.exists():
            self.skipTest("Paced PQI sample has not been fetched")
        content = gzip.decompress(path.read_bytes())
        parsed = gaps.parse_detail(
            content, "2011-0484", "파크골프 지도자", "사단법인 한국프로파크골프협회"
        )
        self.assertIn("마스터(경영)", parsed["grade"])
        self.assertIsNone(parsed["job_duties"])
        self.assertEqual(parsed["website"], "https://www.parkgolf.or.kr")

    def test_malformed_official_homepage_is_not_published(self):
        path = gaps.ROOT / "raw" / "pqi_recent_detail_pages_20261201" / "2011-0484.html.gz"
        content = gzip.decompress(path.read_bytes()).decode("utf-8")
        for homepage in ("bad host", "https://invalid", "https://example..com",
                         "https://example.com:bad"):
            soup = BeautifulSoup(content, "html.parser")
            heading = soup.find("th", string=lambda value: value and value.strip() == "홈페이지")
            anchor = heading.find_next_sibling("td").find("a")
            anchor["href"] = f"javascript:homePage('{homepage}')"
            parsed = gaps.parse_detail(
                str(soup).encode("utf-8"), "2011-0484", "파크골프 지도자",
                "사단법인 한국프로파크골프협회",
            )
            self.assertIsNone(parsed["website"], homepage)

    def test_apply_only_blank_fields_with_provenance(self):
        with sqlite3.connect(":memory:") as connection:
            build_catalog.create_schema(connection)
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO source_dataset VALUES(?,?,?,?,?,?,?,?,?)",
                ("pqi_current_20261128", "현행 등록", "한국직업능력연구원",
                 "https://www.pqi.or.kr/inf/qul/infQulList.do", "raw/example.json",
                 "2026-11-28T00:00:00+09:00", None, "sample", 1),
            )
            connection.execute(
                "INSERT INTO qualification(id,family,name,managing_body,status,overview,source_id,source_row) "
                "VALUES(?,?,?,?,?,?,?,?)",
                ("P:" + IDENTITY[0], "private", IDENTITY[1], IDENTITY[2],
                 "등록완료", "기존 공식 개요", "pqi_current_20261128", 1),
            )
            with zipfile.ZipFile(ARCHIVE) as archive:
                raw = archive.read(MEMBER)
            relative = str(ARCHIVE.relative_to(gaps.ROOT)).replace("\\", "/")
            record = {"id": "P:" + IDENTITY[0], "name": IDENTITY[1],
                      "managing_body": IDENTITY[2], "source_id": "pqi_current_20261128",
                      "overview": "기존 공식 개요", "grade": None,
                      "ministry": None, "job_duties": None}
            candidate = gaps._candidate(record, raw, relative, MEMBER, "138408", gaps.digest(ARCHIVE.read_bytes()))
            staging = {"pqi_link_source_id": "pqi_current_20261128",
                       "archives": {relative: gaps.digest(ARCHIVE.read_bytes())},
                       "checked_at_kst": "2026-12-01T00:00:00+09:00",
                       "entries": [candidate]}
            self.assertEqual(gaps.apply_verified(connection, staging),
                             {"overview": 0, "grade": 1, "ministry": 1, "job_duties": 1})
            self.assertEqual(gaps.apply_verified(connection, staging),
                             {"overview": 0, "grade": 0, "ministry": 0, "job_duties": 0})
            row = connection.execute(
                "SELECT overview,grade,ministry FROM qualification WHERE id=?",
                (record["id"],),
            ).fetchone()
            self.assertEqual(tuple(row), ("기존 공식 개요", "1급,2급", "과학기술정보통신부"))
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM qualification_field_evidence"
            ).fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
