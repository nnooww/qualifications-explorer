"""Import KCHA's 2026-exam certificate issuance opening as a separate fact.

The examination has ended and KCHA published results on 2026-11-26. This
module intentionally creates no exam_event rows. Its default mode verifies
the reviewed snapshots and writes an audit; --apply changes the selected DB.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import upsert_source


ROOT = Path(__file__).resolve().parent
SOURCE_ID = "kcha-2026-certificate-issuance-opening"
NOTICE_URL = "http://www.kcha.or.kr/center/board/notice/view?idx=44674"
IMAGE_URL = "http://www.kcha.or.kr/download/14522"
NOTICE = ROOT / "raw/kcha_2026_results_notice_20261205_agent.html"
IMAGE = ROOT / "raw/kcha_2026_results_notice_image_20261204_agent.jpg"
PQI_AUDIT = ROOT / "audit_pqi_acquisition_2025.json"
AUDIT = ROOT / "audit_kcha_2026_certificate_issuance_agent.json"
ISSUE_START = "2027-03-03"
EXAM_YEAR = "2026"

EXPECTED_HASHES = {
    NOTICE: "c42bf9b39a77d68508cb17c7fb02ddbb6e17bceb933c14d6acb799b6dbc351fc",
    IMAGE: "d4218f472bfff6e297c3f8de6de9e6884cf682ecd186aef23aa7dc9bbefb282a",
    ROOT / "raw/private_b_pqi_2008-0033_20261125.html":
        "59da66aaecf5e3e398ec533812d09af46e7507b83fbea279d23802bd7924107f",
    ROOT / "raw/private_b_pqi_2008-0389_20261125.html":
        "e98b0542605ddc1054f6d1f67a37fb7d7f1eeff2087a128f2b008a37cf80ab72",
    ROOT / "raw/kcha_2026_exam_issuer_direct_20261205_agent.pdf":
        "9ca4594e8fcd713bd327f1703e723659e6b6edfc63430428a3877abea65573c4",
    ROOT / "raw/kcha_2026_health_insurance_issuer_direct_20261205_agent.pdf":
        "1b3451a2d68339c1352e18397356cdeaee2ba797bb21428e6c884509502a3d63",
    ROOT / "raw/kcha_2026_exam_issuer_notice_university_mirror_20261125.pdf":
        "19290b2c6b9c41ceb1a7fc6b00cfe52b24cdd1cffc65acfacb6ba78610317727",
}
QUALIFICATIONS = {
    "P:2008-0033": ("병원행정사", "1689"),
    "P:2008-0389": ("건강보험사", "1040"),
}
ISSUER = "(사)대한병원행정관리자협회"


def validate_snapshots() -> dict:
    for path, expected in EXPECTED_HASHES.items():
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Reviewed official snapshot changed: {path.name}")

    soup = BeautifulSoup(NOTICE.read_bytes(), "html.parser")
    title = soup.select_one(".b-boardview-top__title")
    if title is None or title.get_text(" ", strip=True) != (
        "2026년 국가공인 병원행정사 및 건강보험사 자격시험 결과발표"
    ):
        raise ValueError("KCHA results notice does not name both qualifications")
    metadata = soup.select_one(".b-boardview-top-desc")
    if metadata is None or "2026-11-26 13:58" not in metadata.get_text(" ", strip=True):
        raise ValueError("KCHA actual results notice date changed")
    notice_image = soup.select_one('.b-boardview-content img[src="/download/14522"]')
    if notice_image is None:
        raise ValueError("KCHA notice no longer points to the reviewed issuance image")

    # The image was manually read and pinned byte-for-byte: it states
    # "자격증 발급 : 2027년 3월 3일부터 ~" under the heading for both certificates.
    pqi = json.loads(PQI_AUDIT.read_text(encoding="utf-8"))
    acquisitions = {}
    for qid, (name, expected_count) in QUALIFICATIONS.items():
        registration = qid[2:]
        matches = [item for item in pqi["details"]
                   if item["registration_number"] == registration]
        if len(matches) != 1:
            raise ValueError(f"PQI acquisition evidence missing: {qid}")
        item = matches[0]
        count = int(expected_count)
        if (item["detail_sha256"] != EXPECTED_HASHES[
                ROOT / f"raw/private_b_pqi_{registration}_20261125.html"]
                or item["list_count_2025"] != count
                or item["grade_sum_2025"] != count
                or not item["list_matches_grade_sum"]
                or count <= 1000):
            raise ValueError(f"PQI 2025 acquisitions do not establish >1000: {qid}")
        acquisitions[qid] = count
    return acquisitions


def validate_catalog(connection: sqlite3.Connection) -> None:
    for qid, (name, _) in QUALIFICATIONS.items():
        row = connection.execute(
            "SELECT name, family, managing_body, status, registration_number "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if row != (name, "private", ISSUER, "등록완료", qid[2:]):
            raise ValueError(f"Current PQI qualification changed: {qid}: {row}")


def apply_issuance(connection: sqlite3.Connection) -> None:
    validate_catalog(connection)
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS certificate_issuance (
                qualification_id TEXT NOT NULL REFERENCES qualification(id),
                exam_year TEXT NOT NULL,
                issue_start TEXT NOT NULL,
                source_id TEXT NOT NULL REFERENCES source_dataset(id),
                source_record_url TEXT NOT NULL,
                source_image_url TEXT NOT NULL,
                source_image_sha256 TEXT NOT NULL,
                PRIMARY KEY(qualification_id, exam_year)
            )
        """)
        for qid in QUALIFICATIONS:
            existing = connection.execute(
                "SELECT source_id FROM certificate_issuance "
                "WHERE qualification_id=? AND exam_year=?", (qid, EXAM_YEAR),
            ).fetchone()
            if existing and existing[0] != SOURCE_ID:
                raise ValueError(f"Another source already supplies issuance: {qid}")
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 병원행정사 및 건강보험사 결과발표와 자격증 발급 안내",
            "provider": ISSUER,
            "source_url": NOTICE_URL,
            "raw_path": str(NOTICE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-26 13:58",
            "sha256": EXPECTED_HASHES[NOTICE],
            "rows": len(QUALIFICATIONS),
        })
        for qid in QUALIFICATIONS:
            connection.execute("""
                INSERT INTO certificate_issuance
                    (qualification_id, exam_year, issue_start, source_id,
                     source_record_url, source_image_url, source_image_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(qualification_id, exam_year) DO UPDATE SET
                    issue_start=excluded.issue_start,
                    source_id=excluded.source_id,
                    source_record_url=excluded.source_record_url,
                    source_image_url=excluded.source_image_url,
                    source_image_sha256=excluded.source_image_sha256
            """, (qid, EXAM_YEAR, ISSUE_START, SOURCE_ID,
                  NOTICE_URL, IMAGE_URL, EXPECTED_HASHES[IMAGE]))


def write_audit(acquisitions: dict, applied: bool) -> None:
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "source_notice_url": NOTICE_URL,
        "source_image_url": IMAGE_URL,
        "source_snapshot_hashes": {
            str(path.relative_to(ROOT)).replace("\\", "/"): sha
            for path, sha in EXPECTED_HASHES.items()
        },
        "issuer_notice_published_kst": "2026-11-26 13:58",
        "exam_year": EXAM_YEAR,
        "certificate_issue_start": ISSUE_START,
        "image_scope": "Notice heading names both hospital administration and health insurance certificates; one issuance start line applies to both.",
        "qualification_ids": list(QUALIFICATIONS),
        "pqi_acquisitions_2025": acquisitions,
        "older_exam_notice_limit": "The earlier university mirror planned a 2026-12-08 result, while direct issuer PDFs planned 2026-11-30. The issuer's 2026-11-26 actual result notice supersedes both plans.",
        "source_direct_exam_pdfs": [
            {"url": "http://www.kcha.or.kr/download/14454", "raw_path": "raw/kcha_2026_exam_issuer_direct_20261205_agent.pdf", "sha256": "9ca4594e8fcd713bd327f1703e723659e6b6edfc63430428a3877abea65573c4"},
            {"url": "http://www.kcha.or.kr/download/14455", "raw_path": "raw/kcha_2026_health_insurance_issuer_direct_20261205_agent.pdf", "sha256": "1b3451a2d68339c1352e18397356cdeaee2ba797bb21428e6c884509502a3d63"},
        ],
        "older_university_mirror": {
            "url": "https://www.sn.ac.kr/bbs/healthcare/829/154873/download.do",
            "raw_path": "raw/kcha_2026_exam_issuer_notice_university_mirror_20261125.pdf",
            "sha256": "19290b2c6b9c41ceb1a7fc6b00cfe52b24cdd1cffc65acfacb6ba78610317727",
            "identical_to_current_issuer_pdf": False,
        },
        "database_applied": applied,
        "exam_events_added": 0,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    acquisitions = validate_snapshots()
    with sqlite3.connect(args.db) as connection:
        validate_catalog(connection)
        if args.apply:
            apply_issuance(connection)
    write_audit(acquisitions, args.apply)
    print(json.dumps({"certificate_issue_start": ISSUE_START,
                      "qualification_ids": list(QUALIFICATIONS),
                      "applied": args.apply, "exam_events_added": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
