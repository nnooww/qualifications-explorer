from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from web import search_index


class SearchRankingTests(unittest.TestCase):
    def test_grade_search_accepts_name_without_latin_suffix(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite3")) as connection:
                connection.executescript("""
                    CREATE TABLE qualification (
                        id TEXT PRIMARY KEY, name TEXT, family TEXT,
                        managing_body TEXT, registration_number TEXT,
                        status TEXT, grade TEXT
                    );
                    CREATE TABLE qnet_catalog_map (
                        qnet_code TEXT, qualification_id TEXT
                    );
                    CREATE TABLE exam_event (
                        qualification_id TEXT, exam_start TEXT,
                        exam_end TEXT, result_date TEXT
                    );
                    INSERT INTO qualification VALUES
                        ('cdt', '코딩창의개발능력(CDT)', 'private', '기관 A', '1',
                         '등록완료', '지도사,1급'),
                        ('plain', 'CDT 지도사', 'private', '기관 B', '2',
                         '등록완료', NULL);
                    INSERT INTO exam_event VALUES
                        ('cdt', '2099-01-01', '2099-01-01', '2099-01-10');
                """)
                self.assertEqual(search_index.search_ids(connection, "코딩창의개발능력 지도사"),
                                 ["cdt"])
                self.assertEqual(search_index.search_ids(connection, "CDT 지도사")[:2],
                                 ["cdt", "plain"])

    def test_grade_name_already_includes_qualification_name(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite3")) as connection:
                connection.executescript("""
                    CREATE TABLE qualification (
                        id TEXT PRIMARY KEY, name TEXT, family TEXT,
                        managing_body TEXT, registration_number TEXT,
                        status TEXT, grade TEXT
                    );
                    CREATE TABLE qnet_catalog_map (
                        qnet_code TEXT, qualification_id TEXT
                    );
                    INSERT INTO qualification VALUES
                        ('hanja', '한자능력급수', 'private', '기관 A', '1',
                         '등록완료', '한자능력급수 6급,한자능력급수 7급');
                """)
                self.assertEqual(search_index.search_ids(connection, "한자능력급수 6급"),
                                 ["hanja"])

    def test_latin_suffix_base_name_prefers_upcoming_issuer(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite3")) as connection:
                connection.executescript("""
                    CREATE TABLE qualification (
                        id TEXT PRIMARY KEY, name TEXT, family TEXT,
                        managing_body TEXT, registration_number TEXT,
                        status TEXT, grade TEXT
                    );
                    CREATE TABLE qnet_catalog_map (
                        qnet_code TEXT, qualification_id TEXT
                    );
                    CREATE TABLE exam_event (
                        qualification_id TEXT, exam_start TEXT,
                        exam_end TEXT, result_date TEXT
                    );
                    INSERT INTO qualification VALUES
                        ('plain', '개인정보관리사', 'private', '기관 A', '1', '등록완료', NULL),
                        ('dated', '개인정보관리사(CPPG)', 'private', '기관 B', '2', '등록완료', NULL);
                    INSERT INTO exam_event VALUES
                        ('dated', '2099-01-01', '2099-01-01', '2099-01-10');
                """)
                self.assertEqual(
                    search_index.search_ids(connection, "개인정보관리사")[:2],
                    ["dated", "plain"],
                )

    def test_exact_grade_search_shows_upcoming_issuer_first(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite3")) as connection:
                connection.executescript("""
                    CREATE TABLE qualification (
                        id TEXT PRIMARY KEY, name TEXT, family TEXT,
                        managing_body TEXT, registration_number TEXT,
                        status TEXT, grade TEXT
                    );
                    CREATE TABLE qnet_catalog_map (
                        qnet_code TEXT, qualification_id TEXT
                    );
                    CREATE TABLE exam_event (
                        qualification_id TEXT, exam_start TEXT,
                        exam_end TEXT, result_date TEXT
                    );
                    INSERT INTO qualification VALUES
                        ('older', '바리스타', 'private', '기관 A', '1', '등록완료', '1급,2급'),
                        ('scheduled', '바리스타', 'private', '기관 B', '2', '등록완료', '1급');
                    INSERT INTO exam_event VALUES
                        ('scheduled', '2099-01-01', '2099-01-01', '2099-01-10');
                """)
                self.assertEqual(
                    search_index.search_ids(connection, "바리스타 1급")[:2],
                    ["scheduled", "older"],
                )

    def test_first_word_cos_beats_unrelated_inner_cos(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite3")) as connection:
                connection.executescript("""
                    CREATE TABLE qualification (
                        id TEXT PRIMARY KEY, name TEXT, family TEXT,
                        managing_body TEXT, registration_number TEXT, status TEXT
                    );
                    CREATE TABLE qnet_catalog_map (
                        qnet_code TEXT, qualification_id TEXT
                    );
                """)
                connection.executemany(
                    "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                    [
                        ("official", "COS(코딩활용능력시험)", "private",
                         "와이비엠", "2021-002223", "등록완료"),
                        ("unrelated", "K·COS BM마스터", "private",
                         "다른 기관", "2019-005220", "등록완료"),
                    ],
                )
                self.assertEqual(
                    search_index.search_ids(connection, "COS")[:2],
                    ["official", "unrelated"],
                )


if __name__ == "__main__":
    unittest.main()
