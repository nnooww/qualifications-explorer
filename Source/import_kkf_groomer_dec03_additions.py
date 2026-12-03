"""Import newly published December 2026 and January 2027 KKF groomer exams.

The direct issuer host fails TLS from this environment. The pinned Jina Reader
copy names the issuer's final URL; dates were also checked on that official
page. Rows in the November 25 snapshot are deliberately excluded.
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
RAW = ROOT / "raw" / "kkf_groomer_applications_proxy_20261203.txt"
OLD_AUDIT = ROOT / "audit_kkf_groomer_applications_20261125.json"
AUDIT = ROOT / "audit_kkf_groomer_dec03_additions.json"
SOURCE_ID = "kkf-groomer-additions-20261203"
SOURCE_URL = "https://www.thekkf.or.kr/new_home/05_license/test_apply.php?t=1"
RETRIEVAL_URL = "https://r.jina.ai/http://www.thekkf.or.kr/new_home/05_license/test_apply.php?t=1"
EXPECTED_SHA256 = "5e8dfa2fe2a3d85c5ae7bded114df8991da56fefe1b0297fd3d1af69e2289189"
QUALIFICATION_ID = "P:2008-0204"
DATE_PATTERN = re.compile(
    r"(?P<start>20\d\d-\d\d-\d\d)\s*~\s*(?P<end>20\d\d-\d\d-\d\d)\s*"
    r"(?P<exam>20\d\d-\d\d-\d\d)"
)
EXPECTED = {
    ("동원대학교", "2026-12-07"): ("2026-11-07", "2026-11-30"),
    ("용인예술과학대학교", "2026-12-11"): ("2026-11-11", "2026-12-04"),
    ("연암대학교", "2026-12-15"): ("2026-11-15", "2026-12-08"),
    ("유한대학교", "2026-12-16"): ("2026-11-16", "2026-12-09"),
    ("천안애견미용학원(동남구점)", "2026-12-23"): ("2026-11-23", "2026-12-16"),
    ("익산애견미용학원", "2026-12-30"): ("2026-11-30", "2026-12-23"),
    ("김재용애견미용학원", "2027-01-06"): ("2026-12-07", "2026-12-30"),
    ("일산에이스애견미용학원", "2027-01-15"): ("2026-12-16", "2027-01-08"),
}


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KKF source snapshot hash changed")
    lines = raw.decode("utf-8").splitlines()
    if f"Final URL: {SOURCE_URL}" not in raw.decode("utf-8"):
        raise ValueError("KKF source snapshot does not identify issuer URL")
    old_rows = json.loads(OLD_AUDIT.read_text(encoding="utf-8"))["events"]
    old_keys = {(row["venue"], row["exam_start"]) for row in old_rows}
    rows = []
    found = set()
    for line_number, line in enumerate(lines, start=1):
        if "애견미용사" not in line:
            continue
        match = DATE_PATTERN.search(line)
        if not match or match["exam"] < "2026-12-03":
            continue
        prefix = line[:match.start()].strip()
        title_end = prefix.find(")")
        if title_end < 0:
            raise ValueError(f"Unexpected KKF list title on line {line_number}")
        title = prefix[:title_end + 1].strip()
        venue = prefix[title_end + 1:].strip()
        key = (venue, match["exam"])
        if key in old_keys:
            continue
        if not re.fullmatch(r"(?:제\d+회\s+)?KKF 자격검정\s*\(애견미용사\)", title):
            raise ValueError(f"Unexpected KKF test on line {line_number}: {title}")
        if key not in EXPECTED or key in found:
            raise ValueError(f"Unexpected or duplicate new 2027 KKF row: {key}")
        registration = (match["start"], match["end"])
        if registration != EXPECTED[key]:
            raise ValueError(f"KKF registration dates differ: {key}: {registration}")
        if not date.fromisoformat(registration[0]) <= date.fromisoformat(registration[1]) < date.fromisoformat(match["exam"]):
            raise ValueError(f"Invalid KKF date order: {key}")
        found.add(key)
        application_note = line[match.end():].strip()
        if application_note in {"해당기관", "모든기관"} and line_number < len(lines) and lines[line_number].strip() == "신청가능":
            application_note += " 신청가능"
        rows.append({
            "line_number": line_number,
            "title": title,
            "venue": venue,
            "registration_start": registration[0],
            "registration_end": registration[1],
            "exam_start": match["exam"],
            "application_note": application_note,
            "source_line": line,
        })
    if found != set(EXPECTED):
        raise ValueError(f"Expected eight new KKF exam rows; found {found}")
    return sorted(rows, key=lambda row: row["exam_start"])


def build_events(connection: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    identity = connection.execute(
        "SELECT name,managing_body,registration_number,status,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if identity != ("애견미용사", "사단법인한국애견연맹", "2008-0204", "등록완료", "private"):
        raise ValueError(f"KKF qualification identity changed: {identity}")
    events = []
    for row in rows:
        existing = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND exam_location=? AND source_id<>?",
            (QUALIFICATION_ID, row["exam_start"], row["venue"], SOURCE_ID),
        ).fetchall()
        if existing:
            raise ValueError(f"KKF exam already supplied by another source: {row['venue']} {row['exam_start']}")
        record_key = f"{row['title']}|{row['venue']}|{row['exam_start']}"
        record_id = hashlib.sha256(record_key.encode("utf-8")).hexdigest()[:20]
        event = empty_event(
            f"{SOURCE_ID}:{record_id}", SOURCE_ID, row["line_number"], "애견미용사", row,
        )
        event.update(
            source_record_id=record_id,
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"{row['title']} ({row['application_note']})",
            exam_kind="자격검정",
            round_label=(re.search(r"제\d+회", row["title"]).group() if re.search(r"제\d+회", row["title"]) else None),
            phase="unspecified",
            phase_raw="자격검정",
            schedule_year="2027",
            schedule_year_basis="official_issuer_application_list_proxy_snapshot",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_start"],
            exam_start=row["exam_start"],
            exam_end=row["exam_start"],
            exam_location=row["venue"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "한국애견연맹 애견미용사 자격검정 원서접수 목록 2026-12-03 추가분",
        "provider": "사단법인한국애견연맹",
        "source_url": SOURCE_URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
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
        events = build_events(connection, rows)
        if args.do_import:
            import_events(connection, events)
    AUDIT.write_text(json.dumps({
        "as_of_kst": "2026-12-03",
        "qualification_id": QUALIFICATION_ID,
        "source_url": SOURCE_URL,
        "retrieval_url": RETRIEVAL_URL,
        "retrieval_note": "Issuer host TLS failed directly; snapshot fetched through Jina Reader, which identifies the issuer final URL.",
        "snapshot_sha256": EXPECTED_SHA256,
        "excluded_prior_snapshot": str(OLD_AUDIT.relative_to(ROOT)),
        "imported": args.do_import,
        "new_exam_events": len(events),
        "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "new_exam_events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
