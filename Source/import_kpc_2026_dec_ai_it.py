"""Audit/import two already-cataloged KPC AI exams from its 2026 calendar."""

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
AUDIT = ROOT / "audit_kpc_2026_dec_ai_it.json"
SOURCE_ID = "kpc-private-2026-dec-ai-it"
SOURCE_URL = "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2026"
SCHEDULE_RAW = "raw/kpc_exam_schedule_2026_live_20261203.html"
SCHEDULE_SHA256 = "58cb3ce378c9cec6f042e6d780dd39f608e8c061841e9a963d55912eaac393f9"
KST = timezone(timedelta(hours=9))
SPECS = {
    "P:2025-007004": {
        "name": "GTQ-AI(그래픽기술자격-AI)",
        "heading": "GTQ-AI(그래픽기술자격 AI)", "table_index": 3,
        "round": "제3회", "pqi_id": 133587, "pqi_slug": "gtq_ai",
        "pqi_sha256": "89fc92174dad8457811b7f120996781053f307b69dc35b86b05aa165dff30e7a",
        "acquisition_note": "Official PQI page has no 2025 acquisition row; cumulative distinct holders unknown.",
    },
    "P:2025-006210": {
        "name": "AIBT(AI비즈니스활용능력)",
        "heading": "AIBT(AI비즈니스 활용능력)", "table_index": 5,
        "round": "제4회", "pqi_id": 130480, "pqi_slug": "aibt",
        "pqi_sha256": "4b50c264d16cc84a2011e081b71b01873a118bcbc184ea662d0249ffef957f7a",
        "acquisition_note": "PQI reports 956 acquisitions in 2025 grade 2; cumulative distinct holders unknown.",
    },
}
HELD_REGISTRATIONS = {"P:2025-006210", "P:2025-007004"}  # AIBT and GTQ-AI unverified.
OFFICIAL_DATE_CELLS = ("11.18 ~ 11.25", "12.19", "27.1.8")


def checked_raw(path: Path, sha256: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError(f"Official snapshot SHA-256 changed: {path}")
    return raw


def source_rows() -> dict[str, tuple[str, ...]]:
    soup = BeautifulSoup(checked_raw(ROOT / SCHEDULE_RAW, SCHEDULE_SHA256).decode("utf-8"),
                         "html.parser")
    if "2026 한국생산성본부" not in soup.get_text(" ", strip=True):
        raise ValueError("KPC schedule year/provider changed")
    tables = soup.find_all("table")
    if len(tables) != 11:
        raise ValueError("KPC 2026 calendar sections changed")
    found = {}
    for qid, spec in SPECS.items():
        table = tables[spec["table_index"]]
        heading = table.find_previous(["h2", "h3", "h4"])
        if heading is None or not heading.get_text(" ", strip=True).startswith(spec["heading"]):
            raise ValueError(f"KPC exam section changed: {qid}")
        rows = []
        for tr in table.find_all("tr"):
            cells = tuple(cell.get_text(" ", strip=True)
                          for cell in tr.find_all("td", recursive=False))
            if cells and cells[0] == spec["round"]:
                rows.append(cells)
        expected = (spec["round"], *OFFICIAL_DATE_CELLS)
        if rows != [expected]:
            raise ValueError(f"KPC official round changed: {qid}: {rows}")
        found[qid] = expected
    return found


def pqi_identity() -> dict[str, dict]:
    evidence = {}
    for qid, spec in SPECS.items():
        raw_path = ROOT / f"raw/kpc_{spec['pqi_slug']}_pqi_20261206.html"
        soup = BeautifulSoup(checked_raw(raw_path, spec["pqi_sha256"]).decode("utf-8"),
                             "html.parser")
        text = soup.get_text(" ", strip=True)
        if not all(part in text for part in (spec["name"], "한국생산성본부", qid[2:])):
            raise ValueError(f"PQI issuer/registration differs: {qid}")
        evidence[qid] = {
            "registration_number": qid[2:],
            "issuer": "한국생산성본부",
            "url": f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={spec['pqi_id']}",
            "raw": str(raw_path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": spec["pqi_sha256"],
            "cumulative_unique_holders": None,
            "cumulative_evidence_note": spec["acquisition_note"],
        }
    return evidence


def build_events() -> tuple[list[dict], dict]:
    source = source_rows()
    evidence = pqi_identity()
    events = []
    for number, (qid, spec) in enumerate(SPECS.items(), 1):
        if qid in HELD_REGISTRATIONS:
            continue
        raw = source[qid]
        event = empty_event(f"{SOURCE_ID}:{qid}:{spec['round']}", SOURCE_ID,
                            number, spec["name"], {
                                "official_row": raw,
                                "pq_registration_number": qid[2:],
                            })
        event.update(
            source_record_id=f"{qid}:2026:{spec['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type="등록민간자격",
            exam_title=f"{spec['name']} 2026년 {spec['round']} 시험",
            exam_kind="정기시험", round_label=spec["round"],
            phase="unspecified", phase_raw="시험", schedule_year="2026",
            schedule_year_basis="official_issuer_schedule",
            registration_start="2026-11-18", registration_end="2026-11-25",
            online_registration_raw=raw[1],
            online_registration_start="2026-11-18",
            online_registration_end="2026-11-25",
            exam_date_raw=raw[2], exam_start="2026-12-19",
            exam_end="2026-12-19", result_date="2027-01-08",
        )
        events.append(event)
    return events, evidence


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for qid, spec in SPECS.items():
        row = connection.execute(
            "SELECT name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (qid,)).fetchone()
        if row != (spec["name"], "private", "한국생산성본부", "등록완료", qid[2:]):
            raise ValueError(f"Existing KPC qualification identity changed: {qid}: {row}")
        if qid not in HELD_REGISTRATIONS and connection.execute(
            "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? "
            "AND exam_start>='2027-01-01'", (qid,)).fetchone()[0] == 0:
            raise ValueError(f"Expected already cataloged 2027 KPC exam missing: {qid}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1",
            (event["qualification_id"], event["exam_start"], SOURCE_ID)).fetchone()
        if duplicate:
            raise ValueError(f"KPC 2026 AI round already saved elsewhere: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    if any(event["qualification_id"] in HELD_REGISTRATIONS for event in events):
        raise ValueError("KPC AI import held until distinct-acquirer threshold is verified")
    if not events:
        raise ValueError("No KPC AI exam is eligible for import")
    verify_catalog(connection, events)
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "한국생산성본부 2026년 12월 AI 자격시험",
            "provider": "한국생산성본부", "source_url": SOURCE_URL,
            "raw_path": SCHEDULE_RAW,
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SCHEDULE_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("KPC AI exam import violates catalog foreign keys")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events, evidence = build_events()
    with sqlite3.connect(args.database, timeout=60) as connection:
        verify_catalog(connection, events)
        if args.do_import:
            import_events(connection, events)
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_schedule": {"url": SOURCE_URL, "raw": SCHEDULE_RAW,
                              "sha256": SCHEDULE_SHA256},
        "source_recheck_note": "Official schedule search snapshot still showed both rows on 2026-12-06; direct KPC HTTP request was blocked, so the 2026-12-03 raw snapshot is SHA-verified.",
        "existing_qualification_only": True,
        "held_qualifications": sorted(HELD_REGISTRATIONS),
        "threshold_note": "AIBT and GTQ-AI remain in the catalog; their exam dates are held until >1,000 distinct cumulative acquirers are verified.",
        "pqi_identity_and_acquisition_status": evidence,
        "events": [{key: event[key] for key in
                    ("id", "qualification_id", "round_label", "registration_start",
                     "registration_end", "exam_start", "result_date", "source_record_url")}
                   for event in events],
        "import_applied": args.do_import,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import}))


if __name__ == "__main__":
    main()
