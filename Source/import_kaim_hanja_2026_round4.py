"""Import the fourth 2026 Hanja vocabulary examination from its issuer notice."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw/kaim_hanja_2026_round4.html"
AUDIT = ROOT / "audit_kaim_hanja_2026_round4.json"
SHA256 = "086a6c29675830c4d99696afbf712b73ee148017797449f74dca2e2068ff2623"
URL = "https://www.kaim.co.kr/type6/board/board_view.php?1=1&code=78&num=33&view_no=3509"
QID = "P:2008-0280"
SOURCE_ID = "kaim-hanja-2026-round4"
KST = timezone(timedelta(hours=9))
NOTICE_TEXT = (
    "◎ 원서 접수일: 2026. 10. 19. ~ 21.",
    "◎ 검정 시행일: 2026. 11. 21.",
    "◎ 합격자발표일: 2026. 12. 11.",
)


def official_notice() -> tuple[str, ...]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Official KAIM notice checksum differs")
    page = BeautifulSoup(raw.decode("euc-kr"), "html.parser")
    if "한자어능력 제4차 정기시험 안내" not in page.get_text(" ", strip=True):
        raise ValueError("Unexpected KAIM notice title")
    paragraphs = [p.get_text(" ", strip=True) for p in page.find_all("p")]
    for line in NOTICE_TEXT:
        if paragraphs.count(line) != 1:
            raise ValueError(f"KAIM notice does not contain exactly one {line}")
    return NOTICE_TEXT


def build_event() -> dict:
    lines = official_notice()
    event = empty_event(
        f"{SOURCE_ID}:exam", SOURCE_ID, 1, "한자어능력",
        {"notice_lines": lines, "notice_posted": "2026-09-21 11:29:33"},
    )
    event.update(
        source_record_id="KAIM-HANJA-2026-4",
        source_record_url=URL,
        qualification_id=QID,
        qualification_type="등록민간자격",
        exam_title="2026년 한자어능력 제4차 정기시험",
        exam_kind="정기시험",
        round_label="제4차",
        phase="unspecified",
        phase_raw="검정",
        schedule_year="2026",
        schedule_year_basis="official_exam_announcement",
        registration_start="2026-10-19",
        registration_end="2026-10-21",
        exam_date_raw="2026. 11. 21.",
        exam_start="2026-11-21",
        exam_end="2026-11-21",
        result_date="2026-12-11",
    )
    return event


def verify_catalog(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT family,name,managing_body,status FROM qualification WHERE id=?", (QID,)
    ).fetchone()
    if row != ("private", "한자어능력", "사단법인 한국정보관리협회", "등록완료"):
        raise ValueError(f"KAIM qualification identity changed: {row}")
    evidence = connection.execute(
        "SELECT annual_reported_count,verdict FROM private_acquisition_evidence "
        "WHERE qualification_id=? AND period_year=2025", (QID,)
    ).fetchone()
    if not evidence or evidence[0] <= 1000 or evidence[1] != "reported_annual_over_1000":
        raise ValueError(f"Cumulative acquisitions above 1000 not established: {evidence}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? AND source_id<>?",
        (QID, "2026-11-21", SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_event(connection: sqlite3.Connection, event: dict) -> tuple[int, int]:
    verify_catalog(connection)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
    ).fetchone()[0]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 한자어능력 제4차 정기시험 안내",
            "provider": "한국정보관리협회",
            "source_url": URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.fromtimestamp(RAW.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-09-21",
            "sha256": SHA256,
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        if errors:
            raise ValueError(f"Foreign key violations: {errors[:3]}")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + 1:
            raise ValueError("Unrelated exam event count changed")
    return before, after


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    event = build_event()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            before, after = import_event(connection, event)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection)
            before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
            after = before
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "official_url": URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": SHA256,
        "registration_start": event["registration_start"],
        "registration_end": event["registration_end"],
        "exam_start": event["exam_start"],
        "result_date": event["result_date"],
        "annual_acquisitions_2025": 2986,
        "events_before": before,
        "events_after": after,
        "imported": args.do_import,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False))


if __name__ == "__main__":
    main()
