"""Apply one verified PQI page in an isolated database."""

import gzip
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import collect_pqi_recent_detail_gaps as bulk
from enrich_pqi_detail_gaps import digest


def detail_html(registration: str) -> bytes:
    return f"""<html><table class="gov_qul_info">
    <tr><th>등록번호</th><td>{registration}</td></tr>
    <tr><th>자격명</th><td>검증자격</td></tr>
    <tr><th>자격발급기관</th><td>검증기관</td></tr>
    <tr><th>주무부처</th><td>교육부</td></tr>
    <tr><th>홈페이지</th><td><a href="javascript:homePage('https://example.org');">홈페이지</a></td></tr>
    </table><table class="board_list"><caption>자격정보 1급</caption>
    <thead><tr><th>1급</th></tr></thead><tbody>
    <tr><th>직무내용</th><td>교육 지도</td></tr>
    </tbody></table></html>""".encode("utf-8")


class ApplyCachedTest(unittest.TestCase):
    def test_exact_identity_and_field_evidence_are_atomic(self):
        with tempfile.TemporaryDirectory(dir=bulk.ROOT) as directory:
            root = Path(directory)
            db = root / "test.sqlite3"
            cache = root / "cache"
            cache.mkdir()
            audit = root / "audit.json"
            page_audit = root / "page_audit.json"
            links = root / "links.json"
            source_id = "pqi_current_test"
            with closing(sqlite3.connect(db)) as connection:
                connection.executescript("""
                    CREATE TABLE source_dataset(id TEXT PRIMARY KEY, retrieved_at_kst TEXT);
                    CREATE TABLE qualification(
                        id TEXT PRIMARY KEY, name TEXT, managing_body TEXT,
                        source_id TEXT, family TEXT, status TEXT, overview TEXT,
                        grade TEXT, ministry TEXT, job_duties TEXT, website TEXT);
                """)
                connection.execute("INSERT INTO source_dataset VALUES(?,?)",
                                   (source_id, "2026-12-01T00:00:00+09:00"))
                for code in ("2026-999999", "2026-999998", "2026-999997"):
                    connection.execute(
                        "INSERT INTO qualification(id,name,managing_body,source_id,family,status) "
                        "VALUES(?,?,?,?,?,?)",
                        ("P:" + code, "검증자격", "검증기관", source_id,
                         "private", "등록완료"),
                    )
                connection.commit()
            audit.write_text(json.dumps({"source_id": source_id,
                                          "checked_at_kst": "2026-12-01T00:00:00+09:00"}),
                             encoding="utf-8")
            page_audit.write_text(json.dumps({"source_id": source_id,
                                              "raw_sha256_by_registration": {
                                                  "2026-999999": digest(detail_html("2026-999999")),
                                                  "2026-999998": digest(detail_html("2026-999999")),
                                                  "2026-999997": digest(detail_html("2026-999997"))}}),
                                  encoding="utf-8")
            links.write_text(json.dumps({"by_qualification": {
                "P:2026-999999": "11", "P:2026-999998": "12"}}), encoding="utf-8")
            (cache / "2026-999999.html.gz").write_bytes(gzip.compress(detail_html("2026-999999")))
            (cache / "2026-999998.html.gz").write_bytes(gzip.compress(detail_html("2026-999999")))
            (cache / "2026-999997.html.gz").write_bytes(gzip.compress(detail_html("2026-999997")))
            with patch.object(bulk, "DATABASE", db), patch.object(bulk, "CACHE_DIR", cache), \
                    patch.object(bulk, "AUDIT", audit), patch.object(bulk, "PAGE_AUDIT", page_audit), \
                    patch.object(bulk, "DETAIL_LINKS", links):
                result = bulk.apply_cached(batch_size=1)
                self.assertEqual(result["applied"], dict.fromkeys(bulk.FIELD_NAMES, 1))
                self.assertEqual(len(result["skipped"]), 2)
                with closing(sqlite3.connect(db)) as connection:
                    good = connection.execute(
                        "SELECT overview,grade,ministry,job_duties,website FROM qualification WHERE id=?",
                        ("P:2026-999999",),
                    ).fetchone()
                    bad = connection.execute(
                        "SELECT id,grade FROM qualification WHERE id IN (?,?) ORDER BY id",
                        ("P:2026-999997", "P:2026-999998"),
                    ).fetchall()
                    evidence = connection.execute(
                        "SELECT COUNT(*) FROM qualification_field_evidence"
                    ).fetchone()[0]
                self.assertEqual(good, ("[1급] 교육 지도", "1급", "교육부",
                                        "[1급] 교육 지도", "https://example.org"))
                self.assertEqual(bad, [("P:2026-999997", None),
                                       ("P:2026-999998", None)])
                self.assertEqual(evidence, 5)


if __name__ == "__main__":
    unittest.main()
