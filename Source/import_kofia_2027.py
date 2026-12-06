"""Import the 2027 official Korea Financial Investment Association annual calendar.

The pinned JSON snapshot is the issuer's own yearly schedule response. Run
without --import to validate the source and catalog and to write the audit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / "raw" / "kofia_annual_all_20261203.json"
AUDIT = ROOT / "audit_kofia_2027_20261203.json"
SOURCE_ID = "kofia-2027-official-calendar"
SOURCE_URL = "https://license.kofia.or.kr/examInfo/examYearly.do"
API_URL = (
    "https://license.kofia.or.kr/examInfo/ajax/examYearlyMstInfo.do"
    "?rcptSttType=ALL&licenseCd=ALL"
)
EXPECTED_SHA256 = "235e672ee39f8d5e28eef9c50eefd53c07a3807512895410a8367e1557cbb3e1"
ISSUER = "한국금융투자협회"
KST = timezone(timedelta(hours=9))

# Association license code -> PQI registration, exact name, expected rounds.
QUALIFICATIONS = {
    "FCS005": ("P:2013-2420", "증권투자권유자문인력", (36, 37, 38)),
    "FCF008": ("P:2013-2423", "펀드투자권유자문인력", (36, 37, 38)),
    "FCD006": ("P:2013-2422", "파생상품투자권유자문인력", (40, 41, 42)),
    "SCS003": ("P:2015-001262", "증권투자권유대행인", (25, 26)),
    "SCF003": ("P:2015-001261", "펀드투자권유대행인", (25, 26)),
    "FWM006": ("P:2013-2421", "투자자산운용사", (48, 49, 50, 51)),
    "FWR005": ("P:2013-2419", "금융투자분석사", (25,)),
    "FWD003": ("P:2013-2424", "재무위험관리사", (19,)),
}
HELD_REGISTRATIONS = {"P:2013-2419"}  # 금융투자분석사: distinct holder count unverified.


def compact_date(raw: str) -> str:
    if not isinstance(raw, str) or len(raw) != 8 or not raw.isdecimal():
        raise ValueError(f"Unexpected official date: {raw!r}")
    return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])).isoformat()


def compact_datetime(raw: str) -> datetime:
    if not isinstance(raw, str) or len(raw) != 14 or not raw.isdecimal():
        raise ValueError(f"Unexpected official date/time: {raw!r}")
    return datetime.strptime(raw, "%Y%m%d%H%M%S")


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KOFIA official JSON differs from the reviewed snapshot")
    data = json.loads(raw)
    if set(data) != {"examSchedList"} or not isinstance(data["examSchedList"], list):
        raise ValueError("Unexpected KOFIA response shape")
    rows = data["examSchedList"]
    if len(rows) != 19:
        raise ValueError(f"Expected 19 issuer rows; received {len(rows)}")
    ids = set()
    rounds: dict[str, list[int]] = {code: [] for code in QUALIFICATIONS}
    for row in rows:
        code = row["licenseCd"]
        if code not in QUALIFICATIONS or row["koreanExamNm"] != QUALIFICATIONS[code][1]:
            raise ValueError(f"Unmapped issuer qualification: {row}")
        round_number = int(row["timeCnt"])
        rounds[code].append(round_number)
        issuer_id = row["examinationCd"]
        if issuer_id in ids or not issuer_id.startswith("2027"):
            raise ValueError(f"Duplicate or unexpected issuer examination code: {issuer_id}")
        ids.add(issuer_id)
        if row["standardY"] != "2027" or row["examinationPblYn"] != "Y":
            raise ValueError(f"Issuer row is not a published 2027 exam: {issuer_id}")
        reg_start = compact_datetime(row["receiptSrtDtTm"])
        reg_end = compact_datetime(row["receiptEndDtTm"])
        extra_end = compact_datetime(row["additionalEnddttm"])
        exam = date.fromisoformat(compact_date(row["examinationDt"]))
        result = date.fromisoformat(compact_date(row["successAnnDt"]))
        if not (reg_start <= reg_end < extra_end
                and extra_end.date() < exam < result
                and exam.year == 2027):
            raise ValueError(f"Invalid registration/exam/result order: {issuer_id}")
        if (row["examinationTm"] != "10:00-12:00"
                or row["successManAnnTm"] != "1000"
                or not row["uExaminationRgnNm"]):
            raise ValueError(f"Unexpected issuer exam detail: {issuer_id}")
    if {code: tuple(values) for code, values in rounds.items()} != {
            code: expected[2] for code, expected in QUALIFICATIONS.items()}:
        raise ValueError(f"KOFIA 2027 exam rounds changed: {rounds}")
    return rows


def check_catalog(connection: sqlite3.Connection) -> None:
    for code, (qid, name, _) in QUALIFICATIONS.items():
        actual = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (qid, name, "private", ISSUER, "등록완료", qid[2:])
        if actual != expected:
            raise ValueError(f"KOFIA/PQI identity mismatch for {code}: {actual}")


def make_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        code = row["licenseCd"]
        qid, name, _ = QUALIFICATIONS[code]
        if qid in HELD_REGISTRATIONS:
            continue
        reg_start = compact_datetime(row["receiptSrtDtTm"])
        reg_end = compact_datetime(row["receiptEndDtTm"])
        exam = compact_date(row["examinationDt"])
        event = empty_event(
            f"{SOURCE_ID}:{row['examinationCd']}", SOURCE_ID, index, name, row,
        )
        event.update(
            source_record_id=row["examinationCd"],
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_code=code,
            qualification_type="등록민간자격",
            exam_title=f"2027년 제{row['timeCnt']}회 {name}",
            exam_kind="정기 자격시험",
            round_label=f"제{row['timeCnt']}회",
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_issuer_json",
            registration_start=reg_start.date().isoformat(),
            registration_end=reg_end.date().isoformat(),
            online_registration_raw=(
                f"{reg_start:%Y.%m.%d %H:%M} ~ {reg_end:%Y.%m.%d %H:%M}"
            ),
            online_registration_start=reg_start.date().isoformat(),
            online_registration_end=reg_end.date().isoformat(),
            exam_date_raw=row["examinationDt"],
            exam_start=exam,
            exam_end=exam,
            exam_start_time=row["examinationTm"].split("-")[0],
            exam_location=row["uExaminationRgnNm"],
            result_date=compact_date(row["successAnnDt"]),
        )
        events.append(event)
    if len(events) != 18 or len({event["id"] for event in events}) != 18:
        raise ValueError("KOFIA event IDs are not unique")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    if any(event["qualification_id"] in HELD_REGISTRATIONS for event in events):
        raise ValueError("Financial analyst import held until distinct-acquirer threshold is verified")
    for event in events:
        conflicts = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>?",
            (event["qualification_id"], event["exam_start"], SOURCE_ID),
        ).fetchall()
        if conflicts:
            raise ValueError(f"KOFIA calendar conflicts with existing exam: {conflicts}")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국금융투자협회 2027년 자격시험 연간일정",
            "provider": ISSUER,
            "source_url": SOURCE_URL,
            "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": EXPECTED_SHA256,
            "rows": len(events),
        })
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
    report = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "issuer": ISSUER,
        "official_schedule_page": SOURCE_URL,
        "official_json_url": API_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": EXPECTED_SHA256,
        "official_rows": len(rows),
        "mapped_pqi_qualifications": len(set(event["qualification_id"] for event in events)),
        "complete_registration_exam_result_rows": sum(
            bool(event["registration_start"] and event["registration_end"]
                 and event["exam_start"] and event["result_date"])
            for event in events
        ),
        "imported": args.do_import,
        "events": [
            {
                "exam_code": event["source_record_id"],
                "qualification_id": event["qualification_id"],
                "qualification_name": event["qualification_name"],
                "round": event["round_label"],
                "registration_start": event["registration_start"],
                "registration_end": event["registration_end"],
                "exam_start": event["exam_start"],
                "result_date": event["result_date"],
            }
            for event in events
        ],
    }
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
