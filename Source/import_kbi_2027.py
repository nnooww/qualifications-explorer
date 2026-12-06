"""Import the Korea Banking Institute's official 2027 qualification calendar.

The source is the issuer's year-filtered schedule JSON.  In particular, the
private-banker second stage is practical training, not an application window,
and its registration fields are blank in the source.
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
SNAPSHOT = ROOT / "raw" / "kbi_exam_calendar_2027_20261201.json"
AUDIT = ROOT / "audit_kbi_2027_20261201.json"
SOURCE_ID = "kbi-2027-official-calendar"
SOURCE_URL = "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=openPage&pageName=qualTestScheduleList"
API_URL = "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=qualTestScheduleList"
EXPECTED_SHA256 = "81e74c81766b85538388d1db14c3b694fdc9dcec56c54602673be1fe465a4e0c"
ISSUER = "(사)한국금융연수원"

# Official KBI qualification code -> exact PQI registration and name.
# Grades Ⅰ and Ⅱ share the same PQI registration.
QUALIFICATIONS = {
    "01": ("P:2008-0438", "신용분석사", "2008-0438"),
    "02": ("P:2008-0439", "여신심사역", "2008-0439"),
    "03": ("P:2008-0440", "국제금융역", "2008-0440"),
    "04": ("P:2008-0441", "자산관리사(FP)", "2008-0441"),
    "05": ("P:2008-0442", "신용위험분석사(CRA)", "2008-0442"),
    "07": ("P:2008-0437", "은행텔러", "2008-0437"),
    "09": ("P:2008-0436", "외환전문역I,II종", "2008-0436"),
    "10": ("P:2008-0436", "외환전문역I,II종", "2008-0436"),
    "14": ("P:2010-0118", "영업점컴플라이언스오피서(은행)", "2010-0118"),
    "15": ("P:2013-0702", "영업점컴플라이언스오피서(보험)", "2013-0702"),
    "16": ("P:2013-0703", "영업점컴플라이언스오피서(증권)", "2013-0703"),
    "25": ("P:2018-004091", "프라이빗뱅커", "2018-004091"),
    "26": ("P:2021-001872", "KBI금융DT테스트", "2021-001872"),
    "28": ("P:2023-004792", "자금세탁방지업무능력검정시험", "2023-004792"),
    "30": ("P:2025-005556", "KBI 금융 AI 리터러시", "2025-005556"),
}
HELD_REGISTRATIONS = {"P:2023-004792"}  # TPAC: distinct cumulative acquirers >1,000 unverified.

OFFICIAL_NAMES = {
    "01": "신용분석사", "02": "여신심사역", "03": "국제금융역",
    "04": "자산관리사(FP)", "05": "신용위험분석사(CRA)",
    "07": "은행텔러", "09": "외환전문역Ⅰ종", "10": "외환전문역Ⅱ종",
    "14": "영업점 컴플라이언스 오피서(은행)",
    "15": "영업점 컴플라이언스 오피서(보험)",
    "16": "영업점 컴플라이언스 오피서(증권)",
    "25": "프라이빗뱅커", "26": "KBI 금융DT 테스트",
    "28": "자금세탁방지 업무능력 검정시험",
    "30": "KBI 금융 AI 리터러시",
}

DATE_PATTERN = re.compile(r"^(\d{2})\.(\d{2}) \(([월화수목금토일])\)$")
WEEKDAYS = "월화수목금토일"
REG_PATTERN = re.compile(r"^(\d{2}\.\d{2} \([월화수목금토일]\))~(\d{2}\.\d{2} \([월화수목금토일]\))$")


def iso_date(raw: str) -> str:
    match = DATE_PATTERN.fullmatch(raw)
    if match is None:
        raise ValueError(f"Unexpected official date: {raw!r}")
    day = date(2027, int(match[1]), int(match[2]))
    if WEEKDAYS[day.weekday()] != match[3]:
        raise ValueError(f"Official date/weekday mismatch: {raw!r}")
    return day.isoformat()


def registration(raw: str) -> tuple[str | None, str | None]:
    if raw == "~":
        return None, None
    match = REG_PATTERN.fullmatch(raw)
    if match is None:
        raise ValueError(f"Unexpected official registration period: {raw!r}")
    start, end = iso_date(match[1]), iso_date(match[2])
    if start > end:
        raise ValueError(f"Registration date order is invalid: {raw!r}")
    return start, end


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KBI source response changed; review a new official snapshot")
    data = json.loads(raw)
    rows = data.get("ds", [])
    if data.get("p_dYy") != "2027" or data.get("totalItemCount") != 33 or len(rows) != 33:
        raise ValueError("The saved KBI response is not the reviewed 2027 calendar")
    seen = set()
    for index, row in enumerate(rows, 1):
        code = row["I_QLFN"]
        if code not in QUALIFICATIONS or row["N_QLFN"] != OFFICIAL_NAMES[code]:
            raise ValueError(f"Unmatched KBI qualification row: {row}")
        if row["D_YY"] != "2027" or row["RNUM"] != index:
            raise ValueError("KBI calendar row order/year changed")
        key = (code, row["Q_NUM"], row["D_OF_APPR"])
        if key in seen:
            raise ValueError(f"Repeated KBI exam code and date: {key}")
        seen.add(key)
        exam, result = iso_date(row["D_OF_APPR"]), iso_date(row["D_SUCC_ANNO"])
        start, end = registration(row["D_INT_ACPT_DT"])
        if not (exam < result and (not end or end < exam)):
            raise ValueError(f"Impossible KBI exam timing: {row}")
        if code == "25" and row["Q_NUM"] == "12":
            if (row["D_CPB2_STR"], row["D_CPB2_END"]) != ("10.23 (토)", "10.30 (토)"):
                raise ValueError("KBI private-banker practical training dates changed")
            if start is not None:
                raise ValueError("KBI private-banker training unexpectedly has registration")
        elif row["D_CPB2_STR"] or row["D_CPB2_END"] or start is None:
            raise ValueError(f"Unexpected KBI supplemental/blank date fields: {row}")
    return rows


def check_catalog(connection: sqlite3.Connection) -> None:
    for code, (qid, name, reg) in QUALIFICATIONS.items():
        actual = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number,grade "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if actual is None or actual[:6] != (qid, name, "private", ISSUER, "등록완료", reg):
            raise ValueError(f"KBI/PQI identity mismatch for {code}: {actual}")
    grade = connection.execute("SELECT grade FROM qualification WHERE id='P:2008-0436'").fetchone()[0]
    if grade != "외환전문역Ⅰ종,외환전문역Ⅱ종":
        raise ValueError("KBI foreign-exchange grades changed")


def make_events(rows: list[dict]) -> list[dict]:
    events = []
    for row in rows:
        code = row["I_QLFN"]
        qid = QUALIFICATIONS[code][0]
        if qid in HELD_REGISTRATIONS:
            continue
        title_name = row["N_QLFN"]
        exam = iso_date(row["D_OF_APPR"])
        result = iso_date(row["D_SUCC_ANNO"])
        start, end = registration(row["D_INT_ACPT_DT"])
        phase, phase_raw, round_label = "unspecified", "시험", f"제{row['Q_SEQ']}회"
        exam_kind = "정기 자격시험"
        exam_end = exam
        if code in ("05", "25"):
            stage = "1차" if row["Q_NUM"] == "11" else "2차"
            if row["Q_NUM"] not in ("11", "12") or row["Q_SEQ"][-1] != row["Q_NUM"][-1]:
                raise ValueError(f"Unexpected KBI stage code: {row}")
            round_label = f"제{row['Q_SEQ'][:-1]}회 {stage}"
            phase_raw = stage
            if code == "05" or stage == "1차":
                phase = "written"
                phase_raw += " 필기시험"
            else:
                phase_raw += " 실무교육"
                exam_kind = "자격 취득 실무교육"
                exam_end = iso_date(row["D_CPB2_END"])
        identifier = f"{SOURCE_ID}:{code}:{row['Q_NUM']}:{exam}"
        event = empty_event(identifier, SOURCE_ID, row["RNUM"], title_name, row)
        event.update(
            source_record_id=f"{code}:{row['Q_NUM']}:{exam}",
            source_record_url=(
                "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=openPage"
                f"&pageName=qualInfo&p_iQlfn={code}&p_dYy=2027&p_qNum={row['Q_NUM']}"
            ),
            qualification_id=qid,
            qualification_type=row["QUAL_TYPE"],
            exam_title=f"2027년 {round_label} {title_name} {phase_raw}",
            exam_kind=exam_kind,
            round_label=round_label,
            phase=phase,
            phase_raw=phase_raw,
            schedule_year="2027",
            schedule_year_basis="official_issuer_json",
            registration_start=start,
            registration_end=end,
            online_registration_raw=row["D_INT_ACPT_DT"] if start else None,
            online_registration_start=start,
            online_registration_end=end,
            exam_date_raw=row["D_OF_APPR"],
            exam_start=exam,
            exam_end=exam_end,
            exam_location=row["N_EXAM_REGN"],
            result_date=result,
        )
        events.append(event)
    if len(events) != 31 or len({event["id"] for event in events}) != 31:
        raise ValueError("KBI event IDs are not unique")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    if any(event["qualification_id"] in HELD_REGISTRATIONS for event in events):
        raise ValueError("TPAC import held until distinct-acquirer threshold is verified")
    # Prevent adding the same KBI/PQI exam via a different source importer.
    for event in events:
        existing = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND phase_raw=? AND source_id<>?",
            (event["qualification_id"], event["exam_start"], event["phase_raw"], SOURCE_ID),
        ).fetchall()
        if existing:
            raise ValueError(f"Existing event conflicts with KBI calendar: {existing}")
    source = {
        "id": SOURCE_ID,
        "title": "한국금융연수원 2027년 자격시험 일정",
        "provider": "(사)한국금융연수원",
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys=ON")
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
        check_catalog(connection)
        events = make_events(rows)
        if args.do_import:
            import_events(connection, events)
    warning = (
        "The official feed labels both July and November 2027 foreign-exchange "
        "grade I exams as round 59; no round number was corrected or inferred."
    )
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_url": API_URL,
        "schedule_page_url": SOURCE_URL,
        "source_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": EXPECTED_SHA256,
        "official_rows": len(rows),
        "mapped_pqi_qualifications": len({event["qualification_id"] for event in events}),
        "event_rows": len(events),
        "imported": args.do_import,
        "warnings": [warning, "Private-banker second-stage registration is blank in the official feed."],
        "events": [{
            "qualification_id": event["qualification_id"],
            "name": event["qualification_name"],
            "round": event["round_label"],
            "phase": event["phase_raw"],
            "registration_start": event["registration_start"],
            "registration_end": event["registration_end"],
            "exam_start": event["exam_start"],
            "exam_end": event["exam_end"],
            "result_date": event["result_date"],
        } for event in events],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
