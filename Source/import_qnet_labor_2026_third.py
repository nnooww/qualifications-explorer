"""Import the still-upcoming 2026 certified labor consultant third exam."""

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
RAW = ROOT / "raw" / "qnet_labor_consultant_2026_third.html"
AUDIT = ROOT / "audit_qnet_labor_2026_third.json"
URL = "https://www.q-net.or.kr/crf005.do?id=crf00503s02&jmCd=9500"
SHA256 = "25c4df7063fe327422d28c067f740e56fc73b53d793bc50e468bafdec6a6a9dc"
SOURCE_ID = "qnet-labor-consultant-2026-third"
QUALIFICATION_ID = "NP:공인노무사"
QNET_CODE = "9500"


def _iso(value: str) -> str:
    match = re.fullmatch(r"(\d{4})\.(\d{2})\.(\d{2})", value)
    if not match:
        raise ValueError(f"Unexpected Q-Net date: {value!r}")
    return "-".join(match.groups())


def _period(value: str) -> tuple[str, str]:
    parts = re.split(r"\s*~\s*", value.strip())
    if len(parts) != 2:
        raise ValueError(f"Unexpected Q-Net period: {value!r}")
    return _iso(parts[0]), _iso(parts[1])


def official_row() -> dict:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Q-Net labor consultant schedule snapshot changed")
    soup = BeautifulSoup(raw, "html.parser")
    candidates = []
    for tr in soup.select("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if cells and re.sub(r"\s+", " ", cells[0]) == "2026년 35회 3차":
            candidates.append(cells)
    if len(candidates) != 1 or len(candidates[0]) != 7:
        raise ValueError(f"Expected one 2026 labor consultant third-stage row: {candidates}")
    cells = candidates[0]
    registration_start, registration_end = _period(cells[1])
    exam = _iso(cells[3])
    result_date, result_date_end = _period(cells[6])
    actual = (registration_start, registration_end, exam, result_date, result_date_end)
    expected = ("2026-07-13", "2026-07-20", "2026-11-27", "2026-12-09", "2027-02-07")
    if actual != expected or not registration_end < exam < result_date <= result_date_end:
        raise ValueError(f"Unexpected reviewed Q-Net dates: {actual}")
    return dict(zip(("registration_start", "registration_end", "exam_start",
                     "result_date", "result_date_end"), actual))


def catalog_identity(connection: sqlite3.Connection, row: dict) -> None:
    qualification = connection.execute(
        "SELECT id,name,family,managing_body,status FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    if qualification != (QUALIFICATION_ID, "공인노무사", "national_professional",
                         "한국산업인력공단", None):
        raise ValueError(f"Q-Net labor consultant identity changed: {qualification}")
    codes = connection.execute(
        "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=?", (QUALIFICATION_ID,)
    ).fetchall()
    if codes != [(QNET_CODE,)]:
        raise ValueError(f"Q-Net labor consultant code changed: {codes}")
    duplicate = connection.execute(
        "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND phase='practical_or_oral' AND source_id<>? LIMIT 1",
        (QUALIFICATION_ID, row["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError("Another source already records the third-stage exam")


def build_event(row: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, "공인노무사", row)
    event.update(
        source_record_id="2026:35:3", source_record_url=URL,
        qualification_id=QUALIFICATION_ID, qualification_code=QNET_CODE,
        qualification_type="국가전문자격", exam_kind="국가전문자격시험",
        exam_title="2026년 제35회 공인노무사 3차 면접", round_label="제35회 3차",
        phase="practical_or_oral", phase_raw="3차 면접",
        schedule_year="2026", schedule_year_basis="official_qnet_schedule_table",
        registration_start=row["registration_start"], registration_end=row["registration_end"],
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        exam_date_raw=row["exam_start"], exam_start=row["exam_start"], exam_end=row["exam_start"],
        result_date=row["result_date"], result_date_end=row["result_date_end"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2026년 제35회 공인노무사 3차 시험일정",
            "provider": "한국산업인력공단", "source_url": URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SHA256, "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identity(connection, row)
        event = build_event(row)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "source_url": URL, "source_sha256": SHA256,
        "qualification_id": QUALIFICATION_ID, "qnet_code": QNET_CODE,
        "row": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
