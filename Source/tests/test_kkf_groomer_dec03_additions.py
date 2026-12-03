import sqlite3
import unittest

from import_kkf_groomer_dec03_additions import build_events, official_rows


class KkfGroomerDec03Tests(unittest.TestCase):
    def test_pinned_official_rows_have_exact_registration_and_exam_dates(self):
        rows = official_rows()
        self.assertEqual(
            [(row["venue"], row["registration_start"], row["registration_end"], row["exam_start"]) for row in rows],
            [
                ("동원대학교", "2026-11-07", "2026-11-30", "2026-12-07"),
                ("용인예술과학대학교", "2026-11-11", "2026-12-04", "2026-12-11"),
                ("연암대학교", "2026-11-15", "2026-12-08", "2026-12-15"),
                ("유한대학교", "2026-11-16", "2026-12-09", "2026-12-16"),
                ("천안애견미용학원(동남구점)", "2026-11-23", "2026-12-16", "2026-12-23"),
                ("익산애견미용학원", "2026-11-30", "2026-12-23", "2026-12-30"),
                ("김재용애견미용학원", "2026-12-07", "2026-12-30", "2027-01-06"),
                ("일산에이스애견미용학원", "2026-12-16", "2027-01-08", "2027-01-15"),
            ],
        )

    def test_existing_exam_from_other_source_is_rejected(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE qualification (id TEXT, name TEXT, managing_body TEXT, "
            "registration_number TEXT, status TEXT, family TEXT)"
        )
        connection.execute(
            "CREATE TABLE exam_event (id TEXT, qualification_id TEXT, exam_start TEXT, "
            "exam_location TEXT, source_id TEXT)"
        )
        connection.execute(
            "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
            ("P:2008-0204", "애견미용사", "사단법인한국애견연맹", "2008-0204", "등록완료", "private"),
        )
        rows = official_rows()
        self.assertEqual(len(build_events(connection, rows)), 8)
        connection.execute(
            "INSERT INTO exam_event VALUES (?,?,?,?,?)",
            ("prior", "P:2008-0204", "2027-01-06", "김재용애견미용학원", "old-source"),
        )
        with self.assertRaisesRegex(ValueError, "already supplied"):
            build_events(connection, rows)


if __name__ == "__main__":
    unittest.main()
