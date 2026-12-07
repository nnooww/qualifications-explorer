"""The current application tab uses verified windows and counts qualifications."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class OpenRegistrationTabTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            CREATE TABLE source_dataset (id TEXT PRIMARY KEY, source_url TEXT);
            CREATE TABLE qualification (
                id TEXT PRIMARY KEY, name TEXT, family TEXT, grade TEXT,
                managing_body TEXT, ministry TEXT, status TEXT, website TEXT,
                registered_on TEXT, source_id TEXT
            );
            CREATE TABLE exam_event (
                id TEXT PRIMARY KEY, qualification_id TEXT, source_id TEXT,
                source_record_url TEXT, exam_title TEXT, registration_start TEXT,
                registration_end TEXT, exam_start TEXT, exam_end TEXT,
                result_date TEXT, schedule_year_basis TEXT, phase TEXT,
                phase_raw TEXT
            );
            INSERT INTO source_dataset VALUES ('official', 'https://example.org/official');
        """)
        self.connection.executemany(
            "INSERT INTO qualification (id,name,family,status,source_id) VALUES (?,?,?,?,?)",
            [
                ("NT:open-a", "열린 자격 A", "national_technical", "시행중", "official"),
                ("NT:open-b", "열린 자격 B", "national_technical", "시행중", "official"),
                ("NT:closed", "닫힌 자격", "national_technical", "시행중", "official"),
                ("NT:preliminary", "사전공고", "national_technical", "시행중", "official"),
                ("NT:expired", "시험 종료", "national_technical", "시행중", "official"),
                ("NT:invalid", "잘못된 날짜", "national_technical", "시행중", "official"),
                ("NT:tentative", "접수 미확정", "national_technical", "시행중", "official"),
                ("NT:school", "기관 한정", "national_technical", "시행중", "official"),
                ("P:hidden", "등록 취소", "private", "등록취소", "official"),
                ("P:restricted", "기관 전용 시험", "private", "등록완료", "official"),
            ],
        )
        events = [
            ("a1", "NT:open-a", "2026-12-07", "2026-12-07", "2026-12-10", None, None, None),
            ("a0", "NT:open-a", "2026-12-01", "2026-12-07", "2026-12-09", None, None, None),
            ("a2", "NT:open-a", "2026-12-07", "2026-12-08", "2026-12-11", None, None, None),
            ("b", "NT:open-b", "2026-12-01", "2026-12-09", "2026-12-20", None, None, None),
            ("closed", "NT:closed", "2026-12-01", "2026-12-06", "2026-12-10", None, None, None),
            ("pre", "NT:preliminary", "2026-12-01", "2026-12-09", "2026-12-20", None,
             "official_preannouncement_window", None),
            ("expired", "NT:expired", "2026-12-01", "2026-12-09", "2026-12-06", None, None, None),
            ("invalid", "NT:invalid", "2026-12-09", "2026-12-01", "2026-12-20", None,
             None, None),
            ("tentative", "NT:tentative", "2026-12-01", "2026-12-09", "2026-12-20", None,
             None, None),
            ("school", "NT:school", "2026-12-01", "2026-12-09", "2026-12-20", None,
             None, None),
            ("hidden", "P:hidden", "2026-12-01", "2026-12-09", "2026-12-20", None, None,
             None),
            ("restricted", "P:restricted", "2026-12-01", "2026-12-09", "2026-12-20", None,
             None, None),
        ]
        self.connection.executemany("""
            INSERT INTO exam_event (
                id, qualification_id, registration_start, registration_end,
                exam_start, exam_end, schedule_year_basis, result_date,
                source_id, phase, source_record_url
            ) VALUES (?,?,?,?,?,?,?,?, 'official', 'written', 'https://example.org/sitting')
        """, events)
        self.connection.execute(
            "UPDATE exam_event SET source_id='topas-online-test-live-20261206' "
            "WHERE id='restricted'"
        )
        self.connection.execute(
            "INSERT INTO source_dataset VALUES (?, ?)",
            ("topas-online-test-live-20261206", "https://example.org/restricted"),
        )
        for identifier, source_id in (
            ("P:ncook", "ncook-cafe-barista-dec2026-private-high-agent"),
            ("P:kbia", "kbia-cafe-2026-p1"),
            ("P:cbaw", "cbaw-coffee-future-20261206-p01"),
        ):
            self.connection.execute(
                "INSERT INTO source_dataset VALUES (?, ?)",
                (source_id, "https://example.org/school"),
            )
            self.connection.execute(
                "INSERT INTO qualification (id,name,family,status,source_id) "
                "VALUES (?,?,?,?,?)",
                (identifier, identifier, "private", "등록완료", "official"),
            )
            self.connection.execute("""
                INSERT INTO exam_event (
                    id, qualification_id, source_id, registration_start,
                    registration_end, exam_start, phase
                ) VALUES (?,?,?,?,?,?,?)
            """, (identifier, identifier, source_id, "2026-12-01", "2026-12-09",
                  "2026-12-20", "practical"))
        self.connection.executemany(
            "UPDATE exam_event SET exam_title=? WHERE id=?",
            [("해당 기관 소속자만 응시 가능", "a0"),
             ("정기시험(접수 및 성적발표 예정)", "tentative"),
             ("해당기관 신청가능", "school")],
        )
        self.enrichment = patch.object(server, "enrich_qualification_items",
                                       side_effect=lambda _connection, items: items)
        self.enrichment.start()

    def tearDown(self) -> None:
        self.enrichment.stop()
        self.connection.close()

    def browse(self, day: str, **query: str) -> dict:
        params = {"family": ["registration_open"], **{key: [value] for key, value in query.items()}}
        with patch.object(server, "date_today", return_value=day):
            return server.qualifications(self.connection, params)

    def test_inclusive_boundaries_and_representative_sitting(self) -> None:
        first = self.browse("2026-12-07")
        self.assertEqual(first["as_of_date"], "2026-12-07")
        self.assertEqual(first["total"], 2)
        self.assertEqual([item["id"] for item in first["items"]],
                         ["NT:open-a", "NT:open-b"])
        self.assertEqual(first["items"][0]["open_registration"], {
            "registration_start": "2026-12-07",
            "registration_end": "2026-12-08",
            "exam_start": "2026-12-11",
            "exam_end": None,
            "phase": "written",
            "source_url": "https://example.org/sitting",
        })
        second = self.browse("2026-12-08")
        self.assertEqual(second["total"], 2)
        self.assertEqual([item["id"] for item in second["items"]],
                         ["NT:open-b", "NT:open-a"])
        self.assertEqual([item["id"] for item in self.browse("2026-12-09")["items"]],
                         ["NT:open-b"])
        self.assertEqual(self.browse("2026-12-10")["total"], 0)

    def test_newly_opened_first_and_today_deadline_last(self) -> None:
        self.connection.executemany(
            "INSERT INTO qualification (id,name,family,status,source_id) "
            "VALUES (?,?,?,?,?)",
            [("NT:newer", "어제 열린 자격", "national_technical", "시행중", "official"),
             ("NT:today-only", "오늘 마감 자격", "national_technical", "시행중", "official")],
        )
        self.connection.executemany("""
            INSERT INTO exam_event (
                id, qualification_id, source_id, registration_start,
                registration_end, exam_start, phase
            ) VALUES (?, ?, 'official', ?, ?, '2026-12-20', 'written')
        """, [("newer", "NT:newer", "2026-12-06", "2026-12-12"),
              ("today-only", "NT:today-only", "2026-12-07", "2026-12-07")])
        items = self.browse("2026-12-07")["items"]
        self.assertEqual([item["id"] for item in items],
                         ["NT:open-a", "NT:newer", "NT:open-b", "NT:today-only"])
        self.assertEqual(items[0]["open_registration"]["registration_end"],
                         "2026-12-08")
        self.assertEqual(items[-1]["open_registration"]["registration_end"],
                         "2026-12-07")

    def test_search_filters_before_total_and_pagination(self) -> None:
        matches = [
            {"id": "NT:closed", "matched_alias": None, "matched_alias_kind": None},
            {"id": "NT:open-b", "matched_alias": "별칭 B", "matched_alias_kind": "abbreviation"},
            {"id": "NT:open-a", "matched_alias": None, "matched_alias_kind": None},
        ]
        with patch.object(server, "search_matches", return_value=matches) as search:
            first = self.browse("2026-12-07", q="자격", limit="1", page="1")
            second = self.browse("2026-12-07", q="자격", limit="1", page="2")
        search.assert_called_with(self.connection, "자격")
        self.assertEqual(first["total"], 2)
        self.assertEqual([item["id"] for item in first["items"]], ["NT:open-a"])
        self.assertEqual([item["id"] for item in second["items"]], ["NT:open-b"])
        self.assertEqual(second["items"][0]["matched_alias"], "별칭 B")


if __name__ == "__main__":
    unittest.main()
