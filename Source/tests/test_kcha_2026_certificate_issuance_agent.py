"""The 2026 KCHA result notice supplies a certificate issuance opening, not an exam."""

import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from import_kcha_2026_certificate_issuance_agent import (
    IMAGE,
    ISSUE_START,
    NOTICE_URL,
    QUALIFICATIONS,
    ROOT,
    SOURCE_ID,
    apply_issuance,
    validate_snapshots,
)

sys.path.insert(0, str(ROOT / "web"))
from server import qualification_detail  # noqa: E402


class KchaCertificateIssuanceTests(unittest.TestCase):
    def test_official_notice_and_pqi_thresholds(self):
        self.assertEqual(validate_snapshots(), {
            "P:2008-0033": 1689,
            "P:2008-0389": 1040,
        })
        self.assertTrue(IMAGE.read_bytes().startswith(b"\xff\xd8"))

    def test_isolated_import_is_idempotent_and_excludes_exam_events(self):
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "catalog.sqlite3"
            shutil.copyfile(ROOT / "catalog.sqlite3", copy)
            with closing(sqlite3.connect(copy)) as connection:
                before = {qid: connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?", (qid,),
                ).fetchone()[0] for qid in QUALIFICATIONS}
                apply_issuance(connection)
                apply_issuance(connection)
                rows = connection.execute(
                    "SELECT qualification_id,exam_year,issue_start,source_id "
                    "FROM certificate_issuance ORDER BY qualification_id"
                ).fetchall()
                self.assertEqual(rows, [
                    ("P:2008-0033", "2026", ISSUE_START, SOURCE_ID),
                    ("P:2008-0389", "2026", ISSUE_START, SOURCE_ID),
                ])
                for qid in QUALIFICATIONS:
                    self.assertEqual(connection.execute(
                        "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?", (qid,),
                    ).fetchone()[0], before[qid])
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

                connection.row_factory = sqlite3.Row
                for qid in QUALIFICATIONS:
                    detail = qualification_detail(connection, qid)
                    self.assertEqual(len(detail["certificate_issuance"]), 1)
                    fact = detail["certificate_issuance"][0]
                    self.assertEqual((fact["exam_year"], fact["issue_start"]),
                                     ("2026", ISSUE_START))
                    self.assertEqual(fact["source_record_url"], NOTICE_URL)
                    self.assertIn(NOTICE_URL,
                                  {source["source_url"] for source in detail["sources"]})


if __name__ == "__main__":
    unittest.main()
