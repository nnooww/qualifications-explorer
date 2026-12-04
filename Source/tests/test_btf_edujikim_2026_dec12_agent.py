"""Guard current issuer course openings and the online-evaluation window."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_btf_edujikim_2026_dec12_agent as btf


class BtfDecemberEvaluationTests(unittest.TestCase):
    def test_issuer_link_registrations_and_2026_scope(self) -> None:
        btf.official_identity()  # issuer and registration snapshots are hash-pinned
        rounds = btf.official_rounds()
        self.assertEqual(len(rounds), 2)
        self.assertEqual(
            [(row["evaluation_start"], row["evaluation_end"]) for row in rounds],
            [("2026-12-15", "2026-12-31")] * 2,
        )
        self.assertEqual({qid for qid in btf.QUALIFICATIONS}, {
            "P:2010-0266", "P:2010-0265", "P:2012-0918",
            "P:2012-1215", "P:2015-004490", "P:2015-003279",
        })
        self.assertNotIn("P:2017-001784", btf.QUALIFICATIONS)
        courses = btf.currently_open_courses()  # all four official search pages pinned
        self.assertEqual(
            [(row["qualification_id"], row["grade"], row["course_group_id"])
             for row in courses],
            [("P:2010-0266", "3급", "1169"),
             ("P:2010-0265", "1급", "1167"),
             ("P:2010-0265", "3급", "1166")],
        )

    def test_exact_pqi_identity_and_only_online_evaluation_is_exam(self) -> None:
        with closing(sqlite3.connect(
            f"file:{(btf.ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True
        )) as db:
            btf.check_catalog(db)
        events = btf.make_events(btf.official_rounds(), btf.currently_open_courses())
        self.assertEqual(len(events), 3)
        self.assertEqual({event["qualification_id"] for event in events},
                         {"P:2010-0266", "P:2010-0265"})
        for event in events:
            self.assertEqual((event["exam_start"], event["exam_end"]),
                             ("2026-12-15", "2026-12-31"))
            self.assertEqual(event["phase"], "unspecified")
            self.assertEqual(event["phase_raw"], "온라인평가")
            self.assertEqual(event["schedule_year"], "2026")
            self.assertIsNone(event["registration_start"])
            self.assertIsNone(event["registration_end"])
            self.assertIsNone(event["result_date"])

    def test_import_into_memory_is_idempotent(self) -> None:
        events = btf.make_events(btf.official_rounds(), btf.currently_open_courses())
        with closing(sqlite3.connect(
            f"file:{(btf.ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True
        )) as original:
            schemas = [
                original.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
                ).fetchone()[0]
                for name in ("source_dataset", "qualification", "exam_event")
            ]
        with closing(sqlite3.connect(":memory:")) as db:
            for schema in schemas:
                db.execute(schema)
            db.execute(
                "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                ("test-pqi", "test", "test", "https://example.org", "raw/test",
                 "2026-12-04T00:00:00+09:00", None, "test", 3),
            )
            for qid, (name, _, _) in btf.QUALIFICATIONS.items():
                db.execute(
                    "INSERT INTO qualification "
                    "(id,family,name,managing_body,status,registration_number,source_id,source_row) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (qid, "private", name, btf.ISSUER_CATALOG, "등록완료", qid[2:],
                     "test-pqi", 1),
                )
            db.commit()
            btf.check_catalog(db)
            btf.import_events(db, events)
            stale = events[0].copy()
            stale.update(
                id=f"{btf.SOURCE_ID}:stale-unopened-grade",
                qualification_id="P:2012-0918",
                qualification_name="미디어중독상담사",
                source_row=4,
            )
            db.execute(btf.INSERT_EVENT, stale)
            db.commit()
            btf.import_events(db, events)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                           (btf.SOURCE_ID,)).fetchone()[0],
                3,
            )
            self.assertEqual(
                db.execute("SELECT sha256,raw_row_count FROM source_dataset WHERE id=?",
                           (btf.SOURCE_ID,)).fetchone(),
                (btf.EXPECTED_SHA256[btf.SCHEDULE], 3),
            )


if __name__ == "__main__":
    unittest.main()
