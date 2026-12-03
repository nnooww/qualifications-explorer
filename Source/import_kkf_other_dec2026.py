"""Import published December 2026 KKF exams for five additional registrations.

The issuer's TLS endpoint is inaccessible from this machine. These pinned
Jina Reader snapshots identify the final official issuer URLs and preserve
the issuer's application-table rows for audit.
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
AUDIT = ROOT / "audit_kkf_other_dec2026.json"
ISSUER = "사단법인한국애견연맹"
SOURCES = {
    2: ("P:2008-0203", "핸들러", 5, "e7560e3efb06855c2024eeaf1ba1315732a96bf6890915977eba3d19dc63277e"),
    3: ("P:2008-0202", "훈련사", 11, "8107f85d53ce6c45c92c63390e0ce33b6c0a051dd00921a4a4f677bc3ad1551b"),
    4: ("P:2017-004402", "반려동물종합관리사", 1, "8b21b00d090070b7d552b2a1451b5298700300153795563d9c7f1c3b7ed9b4aa"),
    5: ("P:2020-002666", "펫트리머", 2, "fa6f85bb8bcc7584bccc522695781435d21716a58f788916a6aeb588a1f04f36"),
    6: ("P:2022-004084", "반려동물행동교정사", 1, "a353144177074960f6326123c5a24dbeb8a50da6f6e0f4f1b40ef5b2b03d33ec"),
}
ROW = re.compile(
    r"^\|\s*(?P<title>.*?)\s*\|\s*(?P<venue>.*?)\s*\|\s*"
    r"(?P<registration_start>20\d\d-\d\d-\d\d)\s*~\s*"
    r"(?P<registration_end>20\d\d-\d\d-\d\d)\s*\|\s*"
    r"(?P<exam_start>20\d\d-\d\d-\d\d)\s*\|\s*"
    r"(?P<application>.*?)\s*\|$"
)
FIRST_DATE = "2026-12-03"


def source_url(tab: int) -> str:
    return f"https://www.thekkf.or.kr/new_home/05_license/test_apply.php?t={tab}"


def source_id(tab: int) -> str:
    return f"kkf-test-apply-t{tab}-20261203"


def raw_path(tab: int) -> Path:
    return ROOT / "raw" / f"kkf_test_apply_t{tab}_20261203.txt"


def official_rows(tab: int) -> list[dict]:
    qualification_id, name, expected_count, expected_sha = SOURCES[tab]
    raw = raw_path(tab).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError(f"KKF tab {tab} snapshot hash changed")
    snapshot = raw.decode("utf-8")
    if f"Final URL: {source_url(tab)}" not in snapshot:
        raise ValueError(f"KKF tab {tab} snapshot URL differs")
    rows = []
    keys = set()
    for line_number, line in enumerate(snapshot.splitlines(), start=1):
        match = ROW.fullmatch(line)
        if not match or match["exam_start"] < FIRST_DATE:
            continue
        row = match.groupdict()
        if name not in row["title"]:
            raise ValueError(f"KKF tab {tab} listed a different credential: {row['title']}")
        if not date.fromisoformat(row["registration_start"]) <= date.fromisoformat(row["registration_end"]) < date.fromisoformat(row["exam_start"]):
            raise ValueError(f"Invalid KKF tab {tab} date order on line {line_number}")
        key = (row["title"], row["venue"], row["exam_start"])
        if key in keys:
            raise ValueError(f"Duplicate KKF tab {tab} row: {key}")
        keys.add(key)
        row.update(line_number=line_number, qualification_id=qualification_id, qualification_name=name)
        rows.append(row)
    if len(rows) != expected_count:
        raise ValueError(f"Expected {expected_count} KKF tab {tab} future rows; got {len(rows)}")
    return sorted(rows, key=lambda row: (row["exam_start"], row["venue"]))


def build_events(connection: sqlite3.Connection, tab: int, rows: list[dict]) -> list[dict]:
    qualification_id, name, _, _ = SOURCES[tab]
    identity = connection.execute(
        "SELECT name,managing_body,registration_number,status,family FROM qualification WHERE id=?",
        (qualification_id,),
    ).fetchone()
    if identity != (name, ISSUER, qualification_id[2:], "등록완료", "private"):
        raise ValueError(f"KKF tab {tab} PQI identity changed: {identity}")
    events = []
    for row in rows:
        other = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND exam_location=? AND source_id<>?",
            (qualification_id, row["exam_start"], row["venue"], source_id(tab)),
        ).fetchall()
        if other:
            raise ValueError(f"KKF tab {tab} event already has another official source: {other}")
        record_key = "|".join((row["title"], row["venue"], row["exam_start"]))
        record_id = hashlib.sha256(record_key.encode("utf-8")).hexdigest()[:20]
        event = empty_event(
            f"{source_id(tab)}:{record_id}", source_id(tab), row["line_number"], name, row,
        )
        round_match = re.search(r"제\d+회", row["title"])
        phase = "unspecified"
        if tab == 5:
            phase = "written" if "필기" in row["title"] else "practical"
        eligibility = ""
        if row["application"].startswith("해당기관"):
            eligibility = " (해당 기관 소속자만 응시 가능)"
        event.update(
            source_record_id=record_id,
            source_record_url=source_url(tab),
            qualification_id=qualification_id,
            qualification_type="등록민간자격",
            exam_title=row["title"] + eligibility,
            exam_kind="자격검정",
            round_label=round_match.group() if round_match else None,
            phase=phase,
            phase_raw="필기" if phase == "written" else "실기" if phase == "practical" else "자격검정",
            schedule_year="2026",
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


def import_events(connection: sqlite3.Connection, tab: int, events: list[dict]) -> None:
    _, name, _, sha = SOURCES[tab]
    source = {
        "id": source_id(tab),
        "title": f"한국애견연맹 {name} 자격검정 원서접수 목록",
        "provider": ISSUER,
        "source_url": source_url(tab),
        "raw_path": str(raw_path(tab).relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": sha,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id(tab),))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit = {"as_of_kst": "2026-12-03", "issuer": ISSUER,
             "retrieval_note": "Direct issuer TLS failed; Jina Reader copies identify each official final URL.",
             "imported": args.do_import, "sources": [], "events": []}
    with sqlite3.connect(args.database, timeout=30) as connection:
        for tab in SOURCES:
            rows = official_rows(tab)
            events = build_events(connection, tab, rows)
            if args.do_import:
                import_events(connection, tab, events)
            audit["sources"].append({
                "tab": tab, "qualification_id": SOURCES[tab][0], "qualification_name": SOURCES[tab][1],
                "source_url": source_url(tab),
                "retrieval_url": f"https://r.jina.ai/http://www.thekkf.or.kr/new_home/05_license/test_apply.php?t={tab}",
                "raw_path": str(raw_path(tab).relative_to(ROOT)).replace("\\", "/"),
                "sha256": SOURCES[tab][3], "future_events": len(events),
            })
            audit["events"].extend(rows)
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "credentials": len(SOURCES),
                      "future_events": len(audit["events"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
