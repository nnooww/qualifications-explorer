"""Audit or import four KPC IT/design 2026 exams with pending results."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kpc_2026_design_it_results.json"
SOURCE_ID = "kpc-private-2026-design-it-results"
SOURCE_URL = "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2026"
SCHEDULE_RAW = "raw/kpc_exam_schedule_2026_live_20261203.html"
SCHEDULE_SHA256 = "58cb3ce378c9cec6f042e6d780dd39f608e8c061841e9a963d55912eaac393f9"
KST = timezone(timedelta(hours=9))
SPECS = {
    "P:2008-0191": {
        "name": "정보기술자격(ITQ)", "accredited": "공인",
        "table": 0, "heading": "정보기술자격(ITQ)",
        "official_row": ("제16회 특별", "10.22 ~ 10.28", "11.29", "12.18"),
        "registration_start": "2026-10-22", "registration_end": "2026-10-28",
        "exam_start": "2026-11-29", "result_date": "2026-12-18",
        "pqi_id": 325, "pqi_slug": "itq",
        "pqi_sha256": "424fc4d1041a8dfb28b25eaa1dddde210bae23f9058789e3b433e0e4a5975a47",
        "threshold_grade": "A급(공인)", "qualification_type": "공인민간자격",
    },
    "P:2008-0192": {
        "name": "GTQ(그래픽기술자격)", "accredited": "부분공인",
        "table": 1, "heading": "GTQ(그래픽기술자격) / GTQi",
        "official_row": ("제11회", "10.28 ~ 11.4", "11.28", "12.28"),
        "registration_start": "2026-10-28", "registration_end": "2026-11-04",
        "exam_start": "2026-11-28", "result_date": "2026-12-28",
        "pqi_id": 326, "pqi_slug": "gtq",
        "pqi_sha256": "d99dbfe6e1e93da363af36191eb66fcbcd6bfc78ae6f3f54b218a11545da1cd2",
        "threshold_grade": "1급(공인)", "qualification_type": "민간자격",
    },
    "P:2012-0697": {
        "name": "GTQi(그래픽기술자격 일러스트)", "accredited": "부분공인",
        "table": 1, "heading": "GTQ(그래픽기술자격) / GTQi",
        "official_row": ("제11회", "10.28 ~ 11.4", "11.28", "12.28"),
        "registration_start": "2026-10-28", "registration_end": "2026-11-04",
        "exam_start": "2026-11-28", "result_date": "2026-12-28",
        "pqi_id": 5177, "pqi_slug": "gtqi",
        "pqi_sha256": "da74596e830c6a3cdc605f7fd156fd61c12b962ed7932fb3d5b9e3b58d5809c2",
        "threshold_grade": "1급(공인)", "qualification_type": "민간자격",
    },
    "P:2014-5715": {
        "name": "GTQid(그래픽기술자격인디자인)", "accredited": "등록",
        "table": 2, "heading": "GTQid(그래픽기술자격 인디자인)",
        "official_row": ("제4회", "10.28 ~ 11.4", "11.28", "12.28"),
        "registration_start": "2026-10-28", "registration_end": "2026-11-04",
        "exam_start": "2026-11-28", "result_date": "2026-12-28",
        "pqi_id": 21523, "pqi_slug": "gtqid",
        "pqi_sha256": "262d89e5aca26a911910112c716d144a6bd1ee65c07d736edc4a64d9fea1a5ed",
        "threshold_grade": "1급", "qualification_type": "등록민간자격",
    },
}


def schedule_rows() -> list[dict]:
    raw = (ROOT / SCHEDULE_RAW).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEDULE_SHA256:
        raise ValueError("Archived official KPC 2026 schedule SHA-256 changed")
    soup = BeautifulSoup(raw, "html.parser")
    if "2026 한국생산성본부" not in soup.get_text(" ", strip=True):
        raise ValueError("Official KPC schedule year changed")
    tables = soup.find_all("table")
    if len(tables) != 11:
        raise ValueError("KPC 2026 schedule table count changed")
    rows = []
    for qid, spec in SPECS.items():
        table = tables[spec["table"]]
        heading = table.find_previous(["h2", "h3", "h4"])
        if heading is None or not heading.get_text(" ", strip=True).startswith(spec["heading"]):
            raise ValueError(f"KPC 2026 section changed: {qid}")
        matches = []
        for tr in table.find_all("tr"):
            row = tuple(cell.get_text(" ", strip=True)
                        for cell in tr.find_all("td", recursive=False))
            if row and row[0] == spec["official_row"][0]:
                matches.append(row)
        if matches != [spec["official_row"]]:
            raise ValueError(f"Official KPC row changed: {qid}: {matches}")
        if not (spec["registration_start"] <= spec["registration_end"]
                < spec["exam_start"] < spec["result_date"]):
            raise ValueError(f"KPC reviewed date order invalid: {qid}")
        rows.append({"qualification_id": qid, **{
            key: spec[key] for key in
            ("official_row", "registration_start", "registration_end",
             "exam_start", "result_date")}})
    return rows


def pqi_thresholds() -> dict:
    evidence = {}
    for qid, spec in SPECS.items():
        path = ROOT / f"raw/kpc_2026_more_yearend_{spec['pqi_slug']}_pqi_20261206.html"
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != spec["pqi_sha256"]:
            raise ValueError(f"Official PQI archive SHA-256 changed: {qid}")
        soup = BeautifulSoup(raw, "html.parser")
        text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
        if not all(term in text for term in (spec["name"], "한국생산성본부", qid[2:])):
            raise ValueError(f"Official PQI identity changed: {qid}")
        matching = []
        for tr in soup.find_all("tr"):
            row = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            if len(row) >= 7 and row[0] == "2025" and row[1] == spec["threshold_grade"]:
                matching.append(row)
        if len(matching) != 1:
            raise ValueError(f"Official PQI threshold grade missing: {qid}")
        acquired = int(matching[0][5].replace(",", ""))
        if acquired <= 1000:
            raise ValueError(f"Cumulative 1,000 threshold not established: {qid}")
        evidence[qid] = {
            "pqi_url": f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={spec['pqi_id']}",
            "pqi_raw": str(path.relative_to(ROOT)).replace("\\", "/"),
            "pqi_sha256": spec["pqi_sha256"],
            "grade": spec["threshold_grade"], "year": 2025,
            "acquisitions_in_one_year": acquired,
        }
    return evidence


def build_events() -> tuple[list[dict], dict]:
    evidence = pqi_thresholds()
    events = []
    for row in schedule_rows():
        qid = row["qualification_id"]
        spec = SPECS[qid]
        name = spec["name"]
        round_label = spec["official_row"][0]
        event = empty_event(f"{SOURCE_ID}:{qid}:{round_label}", SOURCE_ID,
                            len(events) + 1, name, row)
        event.update(
            source_record_id=f"{qid}:2026:{round_label}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type=spec["qualification_type"],
            exam_title=f"{name} 2026년 {round_label} 시험",
            exam_kind="특별시험" if "특별" in round_label else "정기시험",
            round_label=round_label, phase="unspecified", phase_raw="시험",
            schedule_year="2026", schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=row["official_row"][1],
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["official_row"][2],
            exam_start=row["exam_start"], exam_end=row["exam_start"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events, evidence


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for qid, spec in SPECS.items():
        row = connection.execute(
            "SELECT name,family,managing_body,status,registration_number,accredited "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (spec["name"], "private", "한국생산성본부", "등록완료",
                    qid[2:], spec["accredited"])
        if row != expected:
            raise ValueError(f"KPC qualification identity changed: {qid}: {row}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND round_label=? AND source_id<>?",
            (event["qualification_id"], event["exam_start"],
             event["round_label"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"KPC exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                             (SOURCE_ID,)).fetchone()[0]
    raw_path = ROOT / SCHEDULE_RAW
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "한국생산성본부 2026 IT·디자인 남은 발표",
            "provider": "한국생산성본부", "source_url": SOURCE_URL,
            "raw_path": SCHEDULE_RAW,
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SCHEDULE_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("KPC design/IT import foreign-key violation")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KPC design/IT event count")
    return {"events_before": before, "events_after": after,
            "replaced_source_events": old}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events, evidence = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_schedule": {"url": SOURCE_URL, "raw": SCHEDULE_RAW,
                              "sha256": SCHEDULE_SHA256},
        "source_recheck_note": "Direct KPC request on 2026-12-06 returned a blocked page; the official 2026-12-03 snapshot is SHA-verified.",
        "pqi_cumulative_threshold_evidence": evidence,
        "events": [{key: event[key] for key in (
            "id", "qualification_id", "round_label", "registration_start",
            "registration_end", "exam_start", "result_date", "source_record_url",
        )} for event in events],
        "existing_sources_not_modified": ["kpc-private-2026-december-live",
                                          "kpc-private-2027-pdf"],
        "import_applied": args.do_import, "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import,
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
