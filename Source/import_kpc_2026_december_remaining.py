"""Import six still-upcoming December KPC exams with established registrations."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kpc_exam_schedule_2026_live_20261203.html"
AUDIT = ROOT / "audit_kpc_2026_december_remaining.json"
SOURCE_ID = "kpc-private-2026-december-live"
SOURCE_URL = "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2026"
SHA256 = "58cb3ce378c9cec6f042e6d780dd39f608e8c061841e9a963d55912eaac393f9"

# Official schedule table index: (visible heading prefix, exact December row,
# registered qualification IDs linked to this table). Every award has more than
# 1,000 reported 2025 acquisitions, so its cumulative total necessarily passes
# the user's threshold.
SCHEDULES = {
    0: ("정보기술자격(ITQ)",
        ("제12회", "11.5 ~ 11.11", "12.12", "12.31"),
        ("P:2008-0191",)),
    1: ("GTQ(그래픽기술자격) / GTQi(그래픽기술자격 일러스트)",
        ("제12회", "11.18 ~ 11.25", "12.19", "27.1.8"),
        ("P:2008-0192", "P:2012-0697")),
    4: ("AI-POT(AI프롬프트 활용능력)",
        ("제6회", "11.5 ~ 11.11", "12.12", "12.31"),
        ("P:2024-002196",)),
    6: ("SMAT(서비스경영자격)",
        ("제8회", "11.5 ~ 11.11", "12.12", "12.31"),
        ("P:2013-0384",)),
    10: ("CAD실무능력평가",
         ("제12회", "11.5 ~ 11.11", "12.12", "12.31"),
         ("P:2018-005136",)),
}
IDENTITIES = {
    "P:2008-0191": ("정보기술자격(ITQ)", "2008-0191", "공인"),
    "P:2008-0192": ("GTQ(그래픽기술자격)", "2008-0192", "부분공인"),
    "P:2012-0697": ("GTQi(그래픽기술자격 일러스트)", "2012-0697", "부분공인"),
    "P:2024-002196": ("AI-POT(AI프롬프트활용능력)", "2024-002196", "등록"),
    "P:2013-0384": ("SMAT(서비스경영자격)", "2013-0384", "공인"),
    "P:2018-005136": ("CAD실무능력평가(CAT)", "2018-005136", "등록"),
}


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Reviewed live KPC 2026 schedule changed")
    soup = BeautifulSoup(raw, "html.parser")
    if "2026 한국생산성본부" not in soup.get_text(" ", strip=True):
        raise ValueError("Expected KPC 2026 schedule")
    tables = soup.find_all("table")
    if len(tables) != 11:
        raise ValueError(f"Expected eleven KPC schedule tables, got {len(tables)}")
    rows = []
    for index, (heading_prefix, expected_row, qids) in SCHEDULES.items():
        table = tables[index]
        heading = table.find_previous(["h2", "h3", "h4"])
        if heading is None or not heading.get_text(" ", strip=True).startswith(heading_prefix):
            raise ValueError(f"KPC schedule section changed: {heading_prefix}")
        matches = []
        for tr in table.find_all("tr"):
            cells = tuple(c.get_text(" ", strip=True) for c in
                          tr.find_all("td", recursive=False))
            if cells and cells[0] == expected_row[0]:
                matches.append(cells)
        if matches != [expected_row]:
            raise ValueError(f"KPC December row changed: {heading_prefix}: {matches}")
        # Explicitly map the five reviewed rows; all are November registrations.
        reg_start_day, reg_end_day = (18, 25) if index == 1 else (5, 11)
        registration_start = date(2026, 11, reg_start_day).isoformat()
        registration_end = date(2026, 11, reg_end_day).isoformat()
        exam_day = date(2026, 12, 19 if index == 1 else 12).isoformat()
        result_day = date(2027, 1, 8).isoformat() if index == 1 else date(2026, 12, 31).isoformat()
        if not registration_start < registration_end < exam_day < result_day:
            raise ValueError("KPC December date order invalid")
        for qid in qids:
            rows.append({
                "qualification_id": qid, "round": expected_row[0],
                "registration_start": registration_start,
                "registration_end": registration_end,
                "exam_date": exam_day, "result_date": result_day,
                "official_row": expected_row,
            })
    if len(rows) != 6 or {r["qualification_id"] for r in rows} != set(IDENTITIES):
        raise ValueError("KPC December qualification mapping changed")
    return rows


def catalog_identities(connection: sqlite3.Connection) -> None:
    for qid, (name, registration, accreditation) in IDENTITIES.items():
        row = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number,accredited "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (qid, name, "private", "한국생산성본부", "등록완료",
                    registration, accreditation)
        if row != expected:
            raise ValueError(f"KPC PQI identity changed for {qid}: {row}")
        count = connection.execute(
            "SELECT annual_reported_count FROM private_acquisition_evidence "
            "WHERE qualification_id=? AND period_year=2025", (qid,),
        ).fetchone()
        if count is None or count[0] <= 1000:
            raise ValueError(f"KPC cumulative >1,000 threshold not proven for {qid}: {count}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        qid = row["qualification_id"]
        name, _, accreditation = IDENTITIES[qid]
        event = empty_event(f"{SOURCE_ID}:{qid}", SOURCE_ID, index, name, row)
        event.update(
            source_record_id=f"{qid}:2026:{row['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type="공인민간자격" if accreditation == "공인" else "등록민간자격",
            exam_title=f"{name} 2026년 {row['round']} 시험",
            exam_kind="정기시험", round_label=row["round"],
            phase="unspecified", phase_raw="시험",
            schedule_year="2026", schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
            exam_end=row["exam_date"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "한국생산성본부 2026년 12월 남은 정기 시험",
            "provider": "한국생산성본부", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SHA256, "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identities(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "official_source": SOURCE_URL, "raw_sha256": SHA256,
        "qualification_ids": list(IDENTITIES), "events": rows,
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
