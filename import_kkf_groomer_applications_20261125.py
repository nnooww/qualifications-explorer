"""Import published KKF dog-groomer tests from the issuer's application list.

The issuer host returned 502 from this machine. The pinned text snapshot was
retrieved through Jina Reader from the issuer URL; the intermediate URL and
snapshot hash are recorded so this limitation remains visible.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kkf_groomer_applications_proxy_20261125.txt"
AUDIT = ROOT / "audit_kkf_groomer_applications_20261125.json"
SOURCE_ID = "kkf-groomer-applications-20261125"
SOURCE_URL = "https://www.thekkf.or.kr/new_home/05_license/test_apply.php?t=1"
RETRIEVAL_URL = "https://r.jina.ai/http://www.thekkf.or.kr/new_home/05_license/test_apply.php?t=1"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=339"
EXPECTED_SHA256 = "9454d1071afbac08ed1e3e38c6b929d97aa3e7f369bc25a1e6a2cd4422d24c1e"
QUALIFICATION_ID = "P:2008-0204"
AS_OF = date(2026, 11, 25)
ROW_DATES = re.compile(
    r"(?P<registration_start>20\d\d-\d\d-\d\d)\s*~\s*"
    r"(?P<registration_end>20\d\d-\d\d-\d\d)\s*"
    r"(?P<exam_start>20\d\d-\d\d-\d\d)"
)


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KKF issuer-page snapshot changed; review before importing")
    snapshot = raw.decode("utf-8")
    if f"Final URL: {SOURCE_URL}" not in snapshot:
        raise ValueError("KKF snapshot does not identify the reviewed issuer URL")

    rows = []
    seen = set()
    lines = snapshot.splitlines()
    for line_number, line in enumerate(lines, start=1):
        dates = ROW_DATES.search(line)
        if not dates or dates["exam_start"] < AS_OF.isoformat():
            continue
        prefix = line[:dates.start()].strip()
        title_end = prefix.find(")")
        if title_end < 0:
            continue
        title = prefix[: title_end + 1].strip()
        venue = prefix[title_end + 1 :].strip()
        if "애견미용사" not in title:
            continue
        if not venue or "KKF" not in title or "자격검정" not in title:
            raise ValueError(f"Unrecognised KKF groomer row {line_number}: {prefix!r}")
        registration_start = date.fromisoformat(dates["registration_start"])
        registration_end = date.fromisoformat(dates["registration_end"])
        exam_start = date.fromisoformat(dates["exam_start"])
        if not registration_start <= registration_end < exam_start:
            raise ValueError(f"Invalid registration or test date on row {line_number}")
        key = (title, venue, exam_start.isoformat())
        if key in seen:
            raise ValueError(f"Duplicate KKF test listing: {key}")
        seen.add(key)

        exam_end = exam_start
        range_match = re.search(r"(\d{1,2})월\s*(\d{1,2})일\s*~\s*(\d{1,2})일", title)
        if range_match:
            month, first, last = map(int, range_match.groups())
            if (exam_start.month, exam_start.day) != (month, first):
                raise ValueError(f"KKF nationwide range disagrees with date column: {title}")
            exam_end = date(exam_start.year, month, last)

        application_note = line[dates.end():].strip()
        if (application_note in {"해당기관", "모든기관"}
                and line_number < len(lines)
                and lines[line_number].strip() == "신청가능"):
            application_note += " 신청가능"

        rows.append({
            "line_number": line_number,
            "title": title,
            "venue": venue,
            "registration_start": registration_start.isoformat(),
            "registration_end": registration_end.isoformat(),
            "exam_start": exam_start.isoformat(),
            "exam_end": exam_end.isoformat(),
            "application_note": application_note,
        })

    if len(rows) != 53:
        raise ValueError(f"Expected 53 published future KKF groomer rows, got {len(rows)}")
    if rows[0]["exam_start"] != "2027-01-08" or rows[-1]["exam_start"] != "2026-11-25":
        raise ValueError("KKF listing endpoints changed")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,grade,managing_body,registration_number,status,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(row) if row else None
    expected = {
        "id": QUALIFICATION_ID, "name": "애견미용사",
        "grade": "사범,교사,1급,2급,3급",
        "managing_body": "사단법인한국애견연맹",
        "registration_number": "2008-0204", "status": "등록완료",
        "family": "private",
    }
    if identity != expected:
        raise ValueError(f"PQI registration or issuer changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    record_key = "|".join((row["title"], row["venue"], row["exam_start"]))
    record_id = hashlib.sha256(record_key.encode("utf-8")).hexdigest()[:20]
    event = empty_event(
        f"{SOURCE_ID}:{record_id}", SOURCE_ID, row["line_number"], identity["name"], row,
    )
    round_match = re.search(r"제\s*(\d+)회", row["title"])
    eligibility = ""
    if row["application_note"].startswith("해당기관"):
        eligibility = " (해당 기관 소속자만 응시 가능)"
    elif row["application_note"].startswith("모든기관"):
        eligibility = " (모든 기관 신청 가능)"
    elif row["application_note"].startswith("접수마감"):
        eligibility = " (접수 마감)"
    elif row["application_note"].startswith("접수예정"):
        eligibility = " (접수 예정)"
    event.update(
        source_record_id=record_id, source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title=row["title"] + eligibility, exam_kind="자격검정",
        round_label=f"제{round_match[1]}회" if round_match else None,
        phase="unspecified", phase_raw="자격검정",
        schedule_year=row["exam_start"][:4],
        schedule_year_basis="official_issuer_application_list_proxy_snapshot",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=(
            f"{row['registration_start']}~{row['registration_end']}"
        ),
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=(
            row["exam_start"] if row["exam_start"] == row["exam_end"]
            else f"{row['exam_start']}~{row['exam_end']}"
        ),
        exam_start=row["exam_start"], exam_end=row["exam_end"],
        exam_location=row["venue"],
    )
    return event


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "한국애견연맹 애견미용사 자격검정 원서접수 목록",
        "provider": "사단법인한국애견연맹", "source_url": SOURCE_URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = [build_event(row, identity) for row in rows]
        if args.do_import:
            import_events(connection, events)
    AUDIT.write_text(json.dumps({
        "as_of_kst": AS_OF.isoformat(),
        "qualification_id": QUALIFICATION_ID,
        "pqi_url": PQI_URL,
        "source_url": SOURCE_URL,
        "retrieval_url": RETRIEVAL_URL,
        "retrieval_note": "Issuer host returned 502 directly; snapshot was fetched from issuer URL through Jina Reader.",
        "snapshot_sha256": EXPECTED_SHA256,
        "imported": args.do_import,
        "future_exam_events": len(rows),
        "first_upcoming_date": min(row["exam_start"] for row in rows),
        "last_published_date": max(row["exam_end"] for row in rows),
        "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "imported": args.do_import, "future_exam_events": len(rows),
        "first_upcoming_date": min(row["exam_start"] for row in rows),
        "last_published_date": max(row["exam_end"] for row in rows),
    }))


if __name__ == "__main__":
    main()
