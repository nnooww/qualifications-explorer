"""Import the published Brainsem abacus exam windows for its two PQI registrations."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
IDENTITY = ROOT / "raw" / "brainsem_identity_20261125.html"
SCHEDULE = ROOT / "raw" / "brainsem_schedule_20261125.html"
AUDIT = ROOT / "audit_brainsem_abacus_2026_27.json"
IDENTITY_SHA = "f70fa4db54e162016f21278b4f27f0a2ce78da80c9a2d1d193d61b935dbd82a2"
SCHEDULE_SHA = "52c66d96907d2c8a81507dd34baf9563a3053986a22714a8ba9be61a23696bf2"
IDENTITY_URL = "https://brainsem.co.kr/brain/board.php?board=licenceonly&command=body&config=1&no=1"
SCHEDULE_URL = "https://brainsem.co.kr/brain/board.php?board=licenceonly&command=body&config=5&no=6"
SOURCE_ID = "brainsem-abacus-2026-27"
AS_OF = date(2026, 11, 25)
ISSUER = "한국브레인셈교육연구회"
QUALIFICATIONS = {"2012-0403": "암산", "2012-0404": "주산"}


def pinned(path: Path, expected_sha: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError(f"Official raw source changed: {path}")
    return raw


def page_text(path: Path, expected_sha: str) -> str:
    raw = pinned(path, expected_sha)
    return BeautifulSoup(raw.decode("euc-kr"), "html.parser").get_text(" ", strip=True)


def validate_identity(connection: sqlite3.Connection) -> list[dict]:
    text = page_text(IDENTITY, IDENTITY_SHA)
    if ISSUER not in text:
        raise ValueError("Official issuer name missing from qualification guide")
    rows = []
    for registration, name in QUALIFICATIONS.items():
        if f"{registration} ({name})" not in text:
            raise ValueError(f"Official issuer guide lacks {registration} ({name})")
        row = connection.execute(
            "SELECT id,name,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (f"P:{registration}",)
        ).fetchone()
        actual = dict(row) if row else None
        expected = {
            "id": f"P:{registration}",
            "name": name,
            "managing_body": ISSUER,
            "status": "등록완료",
            "registration_number": registration,
            "family": "private",
        }
        if actual != expected:
            raise ValueError(f"PQI/issuer identity mismatch: {actual!r}")
        rows.append(actual)
    return rows


def published_rounds() -> list[dict]:
    text = page_text(SCHEDULE, SCHEDULE_SHA)
    if "2026년 검정시험 일정" not in text:
        raise ValueError("Expected official schedule heading is absent")
    # The source gives regional examination windows, not a single appointment day.
    expected = [
        (3, "2026. 10. 26 - 11. 15", "11월 : 30 일 ~ 12월 12일", date(2026, 10, 26), date(2026, 11, 15), date(2026, 11, 30), date(2026, 12, 12)),
        (4, "2026. 11. 30 - 12. 20", "2027년 1월 : 4일 ~ 16일", date(2026, 11, 30), date(2026, 12, 20), date(2027, 1, 4), date(2027, 1, 16)),
    ]
    rounds = []
    for number, registration_raw, exam_raw, reg_start, reg_end, exam_start, exam_end in expected:
        round_text = text[text.index(f"{number}회 * 원서접수") :]
        round_text = round_text.split(f"{number + 1}회 * 원서접수", 1)[0]
        if registration_raw not in round_text or exam_raw not in round_text:
            raise ValueError(f"Official exam or application window for round {number} changed")
        if exam_start < AS_OF or reg_start > reg_end or exam_start > exam_end:
            raise ValueError(f"Invalid future exam window for round {number}")
        rounds.append({
            "round": number,
            "registration_start": reg_start.isoformat(),
            "registration_end": reg_end.isoformat(),
            "exam_start": exam_start.isoformat(),
            "exam_end": exam_end.isoformat(),
            "registration_raw": registration_raw,
            "exam_raw": exam_raw,
        })
    return rounds


def make_event(registration: str, name: str, row: dict) -> dict:
    record = f"{registration}:r{row['round']}"
    event = empty_event(f"{SOURCE_ID}:{record}", SOURCE_ID, row["round"], name, row)
    event.update(
        source_record_id=record,
        source_record_url=SCHEDULE_URL,
        qualification_id=f"P:{registration}",
        qualification_type="등록민간자격",
        exam_title=f"브레인셈 {name} 제{row['round']}회 지역별 검정 기간 (응시일 및 시간은 지역별 확인)",
        exam_kind="자격검정",
        round_label=f"제{row['round']}회",
        phase="unspecified",
        phase_raw="주산 및 암산 검정",
        schedule_year=row["exam_start"][:4],
        schedule_year_basis="issuer_2026_annual_exam_calendar",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=row["registration_raw"],
        exam_date_raw=row["exam_raw"],
        exam_start=row["exam_start"],
        exam_end=row["exam_end"],
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        qualifications = validate_identity(connection)
        rounds = published_rounds()
        events = [make_event(reg, name, row) for reg, name in QUALIFICATIONS.items() for row in rounds]
        if args.do_import:
            source = {
                "id": SOURCE_ID,
                "title": "한국브레인셈교육연구회 2026년 주산 및 암산 검정시험 일정",
                "provider": ISSUER,
                "source_url": SCHEDULE_URL,
                "raw_path": str(SCHEDULE.relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": None,
                "sha256": SCHEDULE_SHA,
                "rows": len(events),
            }
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, source)
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
            count = connection.execute("SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
            if count != len(events):
                raise ValueError(f"Expected {len(events)} imported events, found {count}")
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualifications": qualifications,
        "identity_url": IDENTITY_URL,
        "schedule_url": SCHEDULE_URL,
        "identity_raw_path": str(IDENTITY.relative_to(ROOT)).replace("\\", "/"),
        "schedule_raw_path": str(SCHEDULE.relative_to(ROOT)).replace("\\", "/"),
        "identity_sha256": IDENTITY_SHA,
        "schedule_sha256": SCHEDULE_SHA,
        "imported": args.do_import,
        "future_event_count": len(events),
        "published_rounds": rounds,
        "limit": "The official calendar states a regional exam window. Individual examination date, time and center require confirmation by region; result weeks are not exact dates. No cumulative acquisition count was inferred from annual data.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "registrations": list(QUALIFICATIONS)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
