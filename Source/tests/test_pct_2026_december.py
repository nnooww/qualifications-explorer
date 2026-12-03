"""Keep the PCT written and practical stages tied to one official round."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import INSERT_EVENT, create_schema as create_event_schema, empty_event
from import_pct_2026_december import (
    QUALIFICATION_ID, SOURCE_ID, build_events, catalog_identity,
    import_events, official_rows,
)


class PctDecemberTests(unittest.TestCase):
    def test_official_shared_result_applies_to_both_stages(self) -> None:
        rows = official_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["phase"] for row in rows}, {"written", "practical"})
        self.assertEqual({row["exam_date"] for row in rows}, {"2026-12-19"})
        self.assertEqual({row["registration_start"] for row in rows}, {"2026-11-16"})
        self.assertEqual({row["registration_end"] for row in rows}, {"2026-11-20"})
        self.assertEqual({row["result_date"] for row in rows}, {"2027-01-08"})

    def test_import_is_repeatable_and_preserves_other_sources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                create_catalog_schema(connection)
                create_event_schema(connection)
                for source_id in ("test-catalog", "unrelated-exam"):
                    connection.execute(
                        "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                        (source_id, "test", "test", "https://www.pct.or.kr/",
                         "test", "2026-12-03", None, "test", 1),
                    )
                row = base_row(QUALIFICATION_ID, "private", "PC활용능력평가시험(PCT)",
                               {"id": "test-catalog"}, 1)
                row.update(grade="A급,B급", managing_body="(주)피씨티",
                           status="등록완료", registration_number="2008-0643")
                connection.execute(INSERT_QUALIFICATION, row)
                catalog_identity(connection)
                other = empty_event("unrelated", "unrelated-exam", 1,
                                    "PC활용능력평가시험(PCT)", {})
                other.update(qualification_id=QUALIFICATION_ID, phase="written",
                             exam_start="2025-01-01", exam_end="2025-01-01")
                connection.execute(INSERT_EVENT, other)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 2)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE id='unrelated'"
                ).fetchone()[0], 1)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=? "
                    "AND registration_start='2026-11-16' AND registration_end='2026-11-20' "
                    "AND exam_start='2026-12-19' AND result_date='2027-01-08'",
                    (SOURCE_ID,),
                ).fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
