"""Only an officially verified current cumulative total can hide a qualification."""

import sqlite3
import unittest

from web import search_index


class AcquisitionVisibilityTests(unittest.TestCase):
    def test_unknown_current_total_stays_searchable(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        self.addCleanup(lambda: setattr(search_index, "_CACHE", None))
        connection.executescript("""
            CREATE TABLE qualification (
                id TEXT PRIMARY KEY, name TEXT, family TEXT, status TEXT,
                managing_body TEXT, registration_number TEXT
            );
            CREATE TABLE qnet_catalog_map (qnet_code TEXT, qualification_id TEXT);
            CREATE TABLE qualification_acquisition_evidence (
                qualification_id TEXT PRIMARY KEY, lower_bound_count INTEGER,
                verdict TEXT
            );
            INSERT INTO qualification VALUES
                ('P:low', '검증된저취득자격', 'private', '등록완료', '기관', '1'),
                ('P:unknown', '현시점미확인자격', 'private', '등록완료', '기관', '2'),
                ('P:high', '천명초과자격', 'private', '등록완료', '기관', '3'),
                ('P:no_data', '통계없는자격', 'private', '등록완료', '기관', '4');
            INSERT INTO qualification_acquisition_evidence VALUES
                ('P:low', 1000, 'at_or_below_1000_verified'),
                ('P:unknown', 1000, 'current_total_unknown'),
                ('P:high', 1001, 'over_1000_verified');
        """)
        search_index._CACHE = None
        self.assertEqual(search_index.search_matches(connection, "검증된저취득자격"), [])
        for name, expected_id in (
            ("현시점미확인자격", "P:unknown"),
            ("천명초과자격", "P:high"),
            ("통계없는자격", "P:no_data"),
        ):
            matches = search_index.search_matches(connection, name)
            self.assertEqual([match["id"] for match in matches], [expected_id])


if __name__ == "__main__":
    unittest.main()
