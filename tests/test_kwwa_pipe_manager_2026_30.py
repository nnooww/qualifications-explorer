"""Check the official 30th pipe-network manager assessment."""

import sqlite3
import unittest

import import_kwwa_pipe_manager_2026_30 as pipe


class KwwaPipeManager2026Tests(unittest.TestCase):
    def test_official_notice_identifies_training_graduate_assessment(self):
        self.assertEqual(pipe.official_row(), {
            "registration_start": "2026-11-16",
            "registration_end": "2026-11-22",
            "exam_date": "2026-12-05",
            "result_date": "2026-12-21",
            "scope": "양성과정 집체교육 수료자 대상",
        })

    def test_saved_event_identifies_restricted_assessment(self):
        with sqlite3.connect(pipe.ROOT / "catalog.sqlite3") as connection:
            actual = connection.execute(
                "SELECT qualification_id, exam_start, result_date, exam_kind "
                "FROM exam_event WHERE source_id=?", (pipe.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(actual, [(
            "NP:상수도관망시설운영관리사", "2026-12-05", "2026-12-21",
            "양성과정 이수평가",
        )])


if __name__ == "__main__":
    unittest.main()
