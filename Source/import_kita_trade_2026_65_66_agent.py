"""Import the 2026 65th and 66th International Trade Specialist exams.

Only first-grade exams are in the issuer's notices. The result dates are
officially announced dates, not independently verified release timestamps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kita_trade_2026_65_66_official_agent.json"
AUDIT = ROOT / "audit_kita_trade_2026_65_66_agent.json"
SHA256 = "5b389ad7a7c88b59d7bb08dc0ed9b40acf0ca87fbb9fb50a0217840a8fb48841"
SOURCE_ID = "kita-trade-2026-65-66-history"
QUALIFICATION_ID = "P:2008-0013"
SOURCE_URL = "https://newtradecampus.kita.net/page/user_certificate_service_notice"
EXPECTED = {
    65: (23352, 23611, "2026-03-02", "2026-03-15", "2026-03-28", "2026-04-03"),
    66: (23924, 24123, "2026-06-29", "2026-07-12", "2026-07-25", "2026-07-31"),
}
REGISTRATION_TITLE = re.compile(
    r"\((\d{1,2})월\s*(\d{1,2})일 시행\)\s*제(\d+)회 국제무역사 1급 자격시험 "
    r"접수안내\((\d{1,2})/(\d{1,2})\(월\)\s*~\s*(\d{1,2})/(\d{1,2})\(일\)"
)
RESULT_NOTICE = re.compile(
    r"최종 합격자 발표\s*:\s*(2026)\.\s*(\d{1,2})\.\s*(\d{1,2})\(금\)\s*(\d{2}:\d{2})"
)


def read_official_notices() -> tuple[dict, list[dict]]:
    data = RAW.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("KITA source snapshot changed; recheck dates")
    snapshot = json.loads(data)
    if snapshot.get("issuer") != "한국무역협회 무역아카데미":
        raise ValueError("Unexpected KITA source issuer")
    by_seq = {n["post_seq"]: n for n in snapshot["notices"]}
    if len(by_seq) != 4 or set(by_seq) != {23352, 23611, 23924, 24123}:
        raise ValueError("Expected four issuer notices for rounds 65 and 66")
    rows = []
    for round_no, (reg_seq, result_seq, *expected_dates) in EXPECTED.items():
        registration, result = by_seq[reg_seq], by_seq[result_seq]
        if not registration["source_url"].endswith(f"post_seq={reg_seq}"):
            raise ValueError("Registration URL does not match its issuer notice")
        if not result["source_url"].endswith(f"post_seq={result_seq}"):
            raise ValueError("Result URL does not match its issuer notice")
        match = REGISTRATION_TITLE.search(registration["title"])
        if not match or int(match[3]) != round_no:
            raise ValueError(f"Registration notice for round {round_no} is not specific enough")
        if f"제{round_no}회 국제무역사 1급 자격시험" not in result["title"]:
            raise ValueError(f"Result notice mismatches round {round_no}")
        text = BeautifulSoup(result["content_html"], "html.parser").get_text(" ", strip=True)
        result_match = RESULT_NOTICE.search(text)
        if not result_match:
            raise ValueError(f"Issuer result announcement missing for round {round_no}")
        exam_day = date(2026, int(match[1]), int(match[2]))
        reg_start = date(2026, int(match[4]), int(match[5]))
        reg_end = date(2026, int(match[6]), int(match[7]))
        result_day = date(*map(int, result_match.group(1, 2, 3)))
        dates = tuple(x.isoformat() for x in (reg_start, reg_end, exam_day, result_day))
        if dates != tuple(expected_dates):
            raise ValueError(f"KITA round {round_no} dates differ from reviewed notices")
        if not (reg_start.weekday() == 0 and reg_end.weekday() == 6
                and exam_day.weekday() == 5 and result_day.weekday() == 4
                and reg_start < reg_end < exam_day < result_day):
            raise ValueError(f"KITA round {round_no} chronology or weekday mismatch")
        rows.append({
            "round": round_no,
            "registration_start": dates[0],
            "registration_end": dates[1],
            "exam_date": dates[2],
            "result_date": dates[3],
            "result_time": result_match[4],
            "result_status": "issuer_scheduled_announcement",
            "registration_notice_url": registration["source_url"],
            "result_notice_url": result["source_url"],
        })
    return snapshot, rows


def check_catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT family,name,grade,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row != ("private", "국제무역사", "1급,2급", "한국무역협회", "등록완료", "2008-0013"):
        raise ValueError(f"KITA PQI identity has changed: {row}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, start=1):
        round_no = row["round"]
        event = empty_event(
            f"{SOURCE_ID}:{round_no}:first-grade", SOURCE_ID, index, "국제무역사", row,
        )
        event.update(
            source_record_id=f"2026:{round_no}:first-grade",
            source_record_url=row["registration_notice_url"],
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"제{round_no}회 국제무역사 1급 자격시험",
            exam_kind="정기시험",
            round_label=f"제{round_no}회 1급",
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2026",
            schedule_year_basis="official_issuer_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, snapshot: dict, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2026년 제65·66회 국제무역사 1급 공식 접수 및 발표 공지",
        "provider": "한국무역협회 무역아카데미",
        "source_url": SOURCE_URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": snapshot["retrieved_at_kst"],
        "source_modified_at": "2026-07-27",
        "sha256": SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    snapshot, rows = read_official_notices()
    events = build_events(rows)
    with sqlite3.connect(args.database, timeout=30) as connection:
        check_catalog_identity(connection)
        if args.do_import:
            import_events(connection, snapshot, events)
    audit = {
        "qualification_id": QUALIFICATION_ID,
        "issuer": "한국무역협회 무역아카데미",
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": SHA256,
        "scope": "2026년 국제무역사 1급 제65·66회; 2급 및 2027년 날짜는 포함하지 않음",
        "result_date_note": "시험 후 기관 공지에 적힌 합격자 발표 예정일. 실제 게시 시각은 공개 자료에서 별도 확인하지 못함.",
        "events": rows,
    }
    args.audit_output.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
