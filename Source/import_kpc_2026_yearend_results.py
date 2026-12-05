"""Audit or import five unrecorded KPC November exams with December results.

The existing 2026 December and 2027 KPC sources remain separate. Run without
--import to check the archived official plan, PQI evidence and catalog only.
"""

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
AUDIT = ROOT / "audit_kpc_2026_yearend_results.json"
SOURCE_ID = "kpc-private-2026-yearend-results"
SOURCE_URL = "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2026"
SCHEDULE = {
    "raw": "raw/kpc_exam_schedule_2026_live_20261203.html",
    "sha256": "58cb3ce378c9cec6f042e6d780dd39f608e8c061841e9a963d55912eaac393f9",
}
KST = timezone(timedelta(hours=9))
GROUPS = {
    "smat": {
        "table_index": 6, "heading": "SMAT(서비스경영자격)",
        "round": "제7회", "official_row": ("제7회", "10.22 ~ 10.28", "11.28", "12.18"),
        "registration_start": "2026-10-22", "registration_end": "2026-10-28",
        "exam_start": "2026-11-28", "result_date": "2026-12-18",
        "qualifications": ("P:2013-0384",),
    },
    "erp": {
        "table_index": 7, "heading": "ERP정보관리사",
        "round": "제6회", "official_row": ("제6회", "10.28 ~ 11.4", "11.28", "12.15"),
        "registration_start": "2026-10-28", "registration_end": "2026-11-04",
        "exam_start": "2026-11-28", "result_date": "2026-12-15",
        "qualifications": ("P:2008-0193", "P:2008-0194",
                           "P:2008-0195", "P:2008-0196"),
    },
}
QUALIFICATIONS = {
    "P:2013-0384": ("SMAT(서비스경영자격)", "smat", 7385,
                     ("1급(컨설턴트)(공인)", "2급(관리자)(공인)", "3급(실무자)(공인)")),
    "P:2008-0193": ("ERP회계정보관리사", "erp_accounting", 327,
                     ("1급(공인)", "2급(공인)")),
    "P:2008-0194": ("ERP인사정보관리사", "erp_hr", 328,
                     ("1급(공인)", "2급(공인)")),
    "P:2008-0195": ("ERP생산정보관리사", "erp_production", 329,
                     ("1급(공인)", "2급(공인)")),
    "P:2008-0196": ("ERP물류정보관리사", "erp_logistics", 330,
                     ("1급(공인)", "2급(공인)")),
}
PQI_SHA256 = {
    "smat": "01f962a2bc65780e894c4779a2edfdec3d40a73c5b5eb693afe0d787f7f3ce27",
    "erp_accounting": "513cb89c000f2788773fbcb33098ccf3a5fb29ada514a710ea8915449c92a8cd",
    "erp_hr": "9995fd98865126e85c1293960f92a678e5b9ffe33521837a824f7e4ed1f1cc16",
    "erp_production": "fc31590befa6b1359c963e89783aed7d3ff32400f6f477326b64a3269f45991c",
    "erp_logistics": "f280712b07756fa374b9c928c5b794a5435aaa2dc01fa6700aa91608e27d61c0",
}


def checked_schedule() -> BeautifulSoup:
    raw = (ROOT / SCHEDULE["raw"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEDULE["sha256"]:
        raise ValueError("Archived official 2026 KPC schedule SHA-256 changed")
    soup = BeautifulSoup(raw, "html.parser")
    if "2026 한국생산성본부" not in soup.get_text(" ", strip=True):
        raise ValueError("Archived official KPC plan year changed")
    return soup


def schedule_rows() -> list[dict]:
    tables = checked_schedule().find_all("table")
    if len(tables) != 11:
        raise ValueError(f"KPC official schedule table count changed: {len(tables)}")
    rows = []
    for key, spec in GROUPS.items():
        table = tables[spec["table_index"]]
        heading = table.find_previous(["h2", "h3", "h4"])
        if heading is None or not heading.get_text(" ", strip=True).startswith(spec["heading"]):
            raise ValueError(f"KPC official schedule heading changed: {key}")
        matching = [tuple(cell.get_text(" ", strip=True)
                          for cell in tr.find_all("td", recursive=False))
                    for tr in table.find_all("tr")]
        matching = [row for row in matching if row and row[0] == spec["round"]]
        if matching != [spec["official_row"]]:
            raise ValueError(f"KPC official schedule row changed: {key}: {matching}")
        if not (spec["registration_start"] <= spec["registration_end"]
                < spec["exam_start"] < spec["result_date"]):
            raise ValueError(f"Invalid reviewed KPC date order: {key}")
        for qid in spec["qualifications"]:
            rows.append({
                "qualification_id": qid, "group": key, "round": spec["round"],
                "registration_start": spec["registration_start"],
                "registration_end": spec["registration_end"],
                "exam_start": spec["exam_start"],
                "result_date": spec["result_date"],
                "official_row": spec["official_row"],
            })
    if len(rows) != 5 or {row["qualification_id"] for row in rows} != set(QUALIFICATIONS):
        raise ValueError("Expected five distinct KPC qualifications")
    return rows


def pqi_thresholds() -> dict[str, dict]:
    evidence = {}
    for qid, (name, slug, pqi_id, grades) in QUALIFICATIONS.items():
        path = ROOT / f"raw/kpc_2026_final_results_{slug}_20261206.html"
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != PQI_SHA256[slug]:
            raise ValueError(f"KPC PQI archive SHA-256 changed: {qid}")
        soup = BeautifulSoup(raw, "html.parser")
        text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
        if not all(term in text for term in (name, "한국생산성본부", qid[2:])):
            raise ValueError(f"KPC PQI qualification identity changed: {qid}")
        grade_evidence = {}
        for tr in soup.find_all("tr"):
            row = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            if (len(row) >= 7 and row[1] in grades
                    and row[0].isdigit() and row[5].replace(",", "").isdigit()):
                acquired = int(row[5].replace(",", ""))
                if acquired > 1000 and row[1] not in grade_evidence:
                    grade_evidence[row[1]] = {"year": int(row[0]),
                                              "acquisitions_in_one_year": acquired}
        if set(grade_evidence) != set(grades):
            raise ValueError(f"PQI cumulative 1,000 threshold not proved for all grades: {qid}")
        evidence[qid] = {"registration_number": qid[2:],
                         "pqi_url": f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={pqi_id}",
                         "grades": grade_evidence}
    return evidence


def build_events() -> tuple[list[dict], dict]:
    evidence = pqi_thresholds()
    events = []
    for row in schedule_rows():
        qid = row["qualification_id"]
        name = QUALIFICATIONS[qid][0]
        event = empty_event(f"{SOURCE_ID}:{qid}:{row['round']}", SOURCE_ID,
                            len(events) + 1, name, row)
        event.update(
            source_record_id=f"{qid}:2026:{row['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type="공인민간자격",
            exam_title=f"{name} 2026년 {row['round']} 시험",
            exam_kind="정기시험", round_label=row["round"],
            phase="unspecified", phase_raw="시험", schedule_year="2026",
            schedule_year_basis="official_issuer_schedule",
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
    for qid, (name, _slug, _pqi_id, _grades) in QUALIFICATIONS.items():
        row = connection.execute(
            "SELECT name,family,managing_body,status,registration_number,accredited "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (name, "private", "한국생산성본부", "등록완료", qid[2:], "공인")
        if row != expected:
            raise ValueError(f"KPC catalog identity changed: {qid}: {row}")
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
    raw_path = ROOT / SCHEDULE["raw"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국생산성본부 2026년 ERP·SMAT 연말 남은 발표",
            "provider": "한국생산성본부", "source_url": SOURCE_URL,
            "raw_path": SCHEDULE["raw"],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SCHEDULE["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("KPC yearend results foreign-key violation")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KPC yearend event count")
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
        "official_schedule": {"url": SOURCE_URL, **SCHEDULE},
        "pqi_cumulative_threshold_evidence": evidence,
        "pqi_raw_sha256": PQI_SHA256,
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
