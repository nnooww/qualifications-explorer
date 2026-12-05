"""Focused checks for KAIT AI상식 dates and 2027 on-request display."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from import_kait_ai_common_2026_dec_agent import (
    QID, ROOT, SOURCE_ID, checked_audit, import_event, make_event,
)
sys.path.insert(0, str(ROOT / "web"))
import server


OTHER_AI_IDS = ("P:2024-003054", "P:2024-003053", "P:2024-003052")


class KaitAiCommonTest(unittest.TestCase):
    def test_official_identity_and_policy_are_distinct(self) -> None:
        audit, round_ = checked_audit()
        self.assertEqual(audit["registration_number"], "2024-002660")
        self.assertEqual(round_["exam_date"], "2026-12-19")
        self.assertEqual(round_["result_date"], "2027-01-08")
        self.assertFalse(audit["pqi_acquisition_evidence"]["lifetime_unique_over_1000_proven"])
        self.assertEqual(audit["future_events_to_add"], 1)

    def test_temp_import_is_idempotent_and_2027_has_no_invented_date(self) -> None:
        audit, round_ = checked_audit()
        event = make_event(round_)
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(database)) as target:
                    source.backup(target)
            with closing(sqlite3.connect(database)) as connection:
                connection.row_factory = sqlite3.Row
                before = {identifier: connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?", (identifier,),
                ).fetchone()[0] for identifier in OTHER_AI_IDS}
                import_event(connection, audit, event)
                import_event(connection, audit, event)
                rows = connection.execute(
                    "SELECT qualification_id,qualification_type,registration_start,registration_end,"
                    "exam_start,result_date FROM exam_event WHERE source_id=?", (SOURCE_ID,),
                ).fetchall()
                self.assertEqual(len(rows), 1)
                self.assertEqual(tuple(rows[0]), (
                    QID, "등록민간자격", "2026-11-09", "2026-11-18",
                    "2026-12-19", "2027-01-08",
                ))
                after = {identifier: connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?", (identifier,),
                ).fetchone()[0] for identifier in OTHER_AI_IDS}
                self.assertEqual(before, after)

                def lookup_on(day: str) -> dict:
                    item = {"id": QID, "name": "AI활용능력/AI상식", "family": "private",
                            "managing_body": audit["issuer"], "website": "https://www.kait.or.kr",
                            "has_schedule": True}
                    with patch.object(server, "date_today", return_value=day):
                        server.apply_schedule_lookup(connection, item, None, None)
                    return item

                current = lookup_on("2026-12-06")
                self.assertEqual(current["next_exam_start"], "2026-12-19")
                self.assertEqual(current["schedule_lookup"]["date_state"], "dated")
                later = lookup_on("2027-01-09")
                self.assertIsNone(later["next_exam_start"])
                self.assertEqual(later["schedule_lookup"]["date_state"], "individual")
                self.assertEqual(later["schedule_lookup"]["status_label"],
                                 "기관·단체 요청 수시검정")
                self.assertIn("2027년", later["schedule_lookup"]["reason"])
                self.assertEqual(later["schedule_lookup"]["source_url"],
                                 audit["issuer_2027_notice"]["url"])


if __name__ == "__main__":
    unittest.main()
