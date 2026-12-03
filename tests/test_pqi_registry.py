import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import build_catalog
import sync_pqi_registry


class PqiRegistryReconciliationTests(unittest.TestCase):
    def test_sparse_current_list_keeps_same_identity_detail_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / "catalog.sqlite3"
            raw = root / "raw" / "pqi_current_20261201.json"
            raw.parent.mkdir()
            raw.write_text("{}", encoding="utf-8")
            with closing(sqlite3.connect(database)) as connection:
                build_catalog.create_schema(connection)
                connection.execute("""
                    INSERT INTO source_dataset VALUES
                    ('old','Old snapshot','provider','https://example.com',
                     'old.csv','2026-06-30',NULL,'hash',1)
                """)
                connection.execute("""
                    INSERT INTO qualification
                    (id,family,name,managing_body,status,registration_number,
                     overview,website,source_id,source_row)
                    VALUES ('P:2026-000001','private','Stable name','Stable issuer',
                            '등록완료','2026-000001','Verified detail',
                            'https://example.org','old',1)
                """)
                connection.commit()
            snapshot = {
                "retrieved_at_kst": "2026-12-01T10:00:00+09:00", "total": 1,
                "records": [{
                    "registration_number": "2026-000001", "classification": "등록",
                    "name": "Stable name", "managing_body": "Stable issuer",
                    "website": None, "overview": None,
                }],
            }
            with patch.object(sync_pqi_registry, "ROOT", root), patch.object(
                sync_pqi_registry, "DATABASE", database
            ):
                sync_pqi_registry.apply_snapshot(snapshot, raw)
            with closing(sqlite3.connect(database)) as connection:
                self.assertEqual(connection.execute(
                    "SELECT overview,website FROM qualification WHERE id='P:2026-000001'"
                ).fetchone(), ("Verified detail", "https://example.org"))

    def test_unassigned_pqi_test_row_is_audited_but_never_becomes_a_qualification(self):
        html = """<div class='board_info'>총 2 건 ( 1 /1 페이지)</div>
        <table id='qulListTb'><tbody>
        <tr><td>2026-000001</td><td>등록</td><td><a class='qul_search_line'
        href="javascript:detail('123');"><span class='qul_search_text'>정상자격</span></a></td>
        <td><span class='qul_org_text'>정상기관</span></td><td>법인</td></tr>
        <tr><td>미부여</td><td>등록</td><td><a class='qul_search_line'
        href="javascript:detail('135597');"><span class='qul_search_text'>행공테스트2공동ㅇ</span></a></td>
        <td><span class='qul_org_text'>신천인력2</span></td><td>법인</td></tr>
        </tbody></table>""".encode("utf-8")
        excluded = []
        total, pages, records = sync_pqi_registry.parse_page(
            html, excluded_unregistered=excluded
        )
        self.assertEqual((total, pages, len(records)), (2, 1, 1))
        self.assertEqual(records[0]["registration_number"], "2026-000001")
        self.assertEqual(excluded[0]["pqi_detail_id"], "135597")
        with self.assertRaises(ValueError):
            sync_pqi_registry.parse_page(html)

    def test_current_list_adds_new_and_hides_absent_without_claiming_abolition(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / "catalog.sqlite3"
            raw = root / "raw" / "pqi_current_20261124.json"
            raw.parent.mkdir()
            raw.write_text(json.dumps({"records": 2}), encoding="utf-8")
            with closing(sqlite3.connect(database)) as connection:
                build_catalog.create_schema(connection)
                connection.execute("""
                    INSERT INTO source_dataset VALUES
                    ('old','Old snapshot','provider','https://example.com',
                     'old.csv','2026-06-30',NULL,'hash',2)
                """)
                connection.executemany("""
                    INSERT INTO qualification
                    (id,family,name,status,registration_number,source_id,source_row)
                    VALUES (?,'private',?,'등록완료',?,'old',?)
                """, [
                    ("P:2020-000001", "Old name", "2020-000001", 1),
                    ("P:2020-000002", "Absent qualification", "2020-000002", 2),
                ])
                connection.execute("""
                    UPDATE qualification SET overview='Old overview',
                        website='https://old.example'
                    WHERE id='P:2020-000001'
                """)
                connection.commit()
            snapshot = {
                "retrieved_at_kst": "2026-11-24T18:00:00+09:00",
                "total": 2,
                "records": [
                    {"registration_number": "2020-000001", "classification": "등록",
                     "name": "Updated name", "managing_body": "Current issuer",
                     "website": None, "overview": None},
                    {"registration_number": "2026-000003", "classification": "공인",
                     "name": "New qualification", "managing_body": "New issuer",
                     "website": "https://example.org", "overview": "Current overview"},
                ],
            }
            with patch.object(sync_pqi_registry, "ROOT", root), patch.object(
                sync_pqi_registry, "DATABASE", database
            ):
                report = sync_pqi_registry.apply_snapshot(snapshot, raw)
            self.assertEqual((report["active"], report["new"], report["hidden"]), (2, 1, 1))
            with closing(sqlite3.connect(database)) as connection:
                rows = dict(connection.execute("SELECT id,status FROM qualification WHERE family='private'"))
                self.assertEqual(rows["P:2020-000001"], "등록완료")
                self.assertEqual(rows["P:2020-000002"], "현재 등록 목록에 없음")
                self.assertEqual(rows["P:2026-000003"], "등록완료")
                self.assertEqual(connection.execute(
                    "SELECT name,overview,website FROM qualification "
                    "WHERE id='P:2020-000001'"
                ).fetchone(), ("Updated name", None, None))


if __name__ == "__main__":
    unittest.main()
