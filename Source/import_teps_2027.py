"""Import issuer-published 2027 TEPS and first TEPS-S&W/SNULT exams.

The annual TEPS table has all 21 rounds. The issuer's current registration
page publishes the first TEPS-Speaking, TEPS-S&W, and SNULT round. SNULT is
linked only to the six registrations explicitly listed on its current issuer
identity page; older same-name registrations are deliberately excluded.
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
RAW_ANNUAL = ROOT / "raw/teps_2027_schedule_proxy_20261203.txt"
RAW_CURRENT = ROOT / "raw/teps_current_registration_proxy_20261203.txt"
RAW_IDENTITY = {
    "TEPS": ROOT / "raw/teps_teps_identity_proxy_20261203.txt",
    "SPEAKING": ROOT / "raw/teps_speaking_identity_proxy_20261203.txt",
    "SNULT": ROOT / "raw/teps_snult_identity_proxy_20261203.txt",
}
SHA = {
    RAW_ANNUAL.name: "1876dd54eded4c632a2a0292b35b72f30fbb904a63cc3c1c774d330ba4ca842e",
    RAW_CURRENT.name: "2918aadb304a4a74c5ed575ee821a9376512d2c645b3e1eaf1c92cf93349bacf",
    RAW_IDENTITY["TEPS"].name: "12ce62b96e30a7be32fc5df57c1333b37748dd591fe2273954dc7f6012c1dca3",
    RAW_IDENTITY["SPEAKING"].name: "cf6ca01aab024c75ceeeed85d603a718f8505eb8fca5e47e2ca666a813e72738",
    RAW_IDENTITY["SNULT"].name: "a219f5cbf4488c5a3241ba073e8f2c3303cf1d47d56f1412333a85a8a93ede2a",
}
SOURCE_ANNUAL = "teps-2027-annual-schedule-20261203"
SOURCE_CURRENT = "teps-2027-registration-20261203"
URL_ANNUAL = "https://www.teps.or.kr/receiption/examschedule"
URL_CURRENT = "https://www.teps.or.kr/Receiption/Examination"
KST = timezone(timedelta(hours=9))
SNULT = {
    "P:2020-002047": "SNULT일본어",
    "P:2020-002045": "SNULT중국어",
    "P:2020-002044": "SNULT프랑스어",
    "P:2020-002043": "SNULT독일어",
    "P:2020-002042": "SNULT스페인어",
    "P:2020-002041": "SNULT러시아어",
}
SPEAKING = {
    "P:2009-0184": "TEPS-Speaking & Writing",
    "P:2009-0185": "TEPS-Speaking",
}
TEPS_ID = "P:2008-0167"
TEPS_NAME = "TEPS영어능력검정"
DATE_TIME = re.compile(r"(?P<year>\d{2})\.(?P<month>\d{2})\.(?P<day>\d{2})\((?P<weekday>[월화수목금토일])\)(?:\s+(?P<time>\d{2}:\d{2}))?")
WEEKDAYS = "월화수목금토일"


def snapshot(path: Path, url: str) -> str:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA[path.name]:
        raise ValueError(f"TEPS source snapshot changed: {path.name}")
    text = raw.decode("utf-8")
    if f"URL Source: {url}" not in text:
        raise ValueError(f"TEPS snapshot URL mismatch: {path.name}")
    return text


def date_token(value: str) -> tuple[str, str | None]:
    match = DATE_TIME.fullmatch(value.strip())
    if not match:
        raise ValueError(f"Invalid TEPS date: {value!r}")
    day = date(2000 + int(match["year"]), int(match["month"]), int(match["day"]))
    if WEEKDAYS[day.weekday()] != match["weekday"]:
        raise ValueError(f"TEPS weekday differs from date: {value!r}")
    return day.isoformat(), match["time"]


def annual_rows() -> list[dict]:
    text = snapshot(RAW_ANNUAL, URL_ANNUAL)
    rows = []
    for line_no, line in enumerate(text.splitlines(), 1):
        parts = [part.strip() for part in line.strip().strip("|").split("|")]
        if len(parts) != 6 or not parts[0].isdigit():
            continue
        round_no = int(parts[0])
        exam, exam_time = date_token(parts[1])
        reg_start, reg_end = (date_token(part)[0] for part in parts[2].split(" ~ "))
        extra_start, extra_end = (date_token(part)[0] for part in parts[4].split(" ~ "))
        result, result_time = date_token(parts[5])
        if not (reg_start <= reg_end < extra_start <= extra_end < exam < result):
            raise ValueError(f"Invalid TEPS annual order in round {round_no}")
        rows.append({"round": round_no, "line": line_no, "exam": exam,
                     "exam_time": exam_time, "reg_start": reg_start,
                     "reg_end": reg_end, "extra_start": extra_start,
                     "extra_end": extra_end, "result": result,
                     "result_time": result_time})
    if len(rows) != 21 or [r["round"] for r in rows] != list(range(414, 435)):
        raise ValueError("TEPS annual schedule has changed from 21 rounds 414–434")
    return rows


def current_rows() -> dict[str, dict]:
    text = snapshot(RAW_CURRENT, URL_CURRENT)
    expected = {
        "TEPS-Speaking": (214, "2027-02-21"),
        "TEPS-S&W": (214, "2027-02-21"),
        "SNULT": (76, "2027-01-23"),
    }
    rows: dict[str, dict] = {}
    for kind, (round_no, exam_date) in expected.items():
        regular = []
        extra = []
        for line_no, line in enumerate(text.splitlines(), 1):
            if not line.startswith(f"| 제{round_no}회 {kind} 정기시험"):
                continue
            parts = [part.strip() for part in line.strip().strip("|").split("|")]
            if len(parts) != 6:
                raise ValueError(f"Invalid TEPS current row: {line}")
            candidate = {"line": line_no, "range": parts[2], "exam": parts[3], "result": parts[4]}
            (extra if "추가접수" in parts[0] else regular).append(candidate)
        if len(regular) != 1 or len(extra) != 1:
            raise ValueError(f"Missing regular or extra registration for {kind}")
        regular, extra = regular[0], extra[0]
        reg_start, reg_end = regular["range"].split(" ~ ")
        extra_start, extra_end = extra["range"].split(" ~ ")
        exam, exam_time = regular["exam"].split(" ")
        result = regular["result"].split(" ")[0]
        if (regular["exam"], regular["result"]) != (extra["exam"], extra["result"]):
            raise ValueError(f"TEPS regular/extra disagreement for {kind}")
        if not (reg_start <= reg_end < extra_start <= extra_end < exam < result
                and exam == exam_date and len(result) == 10):
            raise ValueError(f"TEPS current order mismatch for {kind}")
        rows[kind] = {"round": round_no, "line": regular["line"], "exam": exam,
                      "exam_time": exam_time, "reg_start": reg_start,
                      "reg_end": reg_end, "extra_start": extra_start,
                      "extra_end": extra_end, "result": result}
    return rows


def check_identities(connection: sqlite3.Connection) -> None:
    identities = {
        TEPS_ID: (TEPS_NAME, "재단법인 서울대학교발전재단", "TEPS"),
        **{qid: (name, "재단법인 서울대학교발전재단", "SPEAKING") for qid, name in SPEAKING.items()},
        **{qid: (name, "국립대학법인 서울대학교", "SNULT") for qid, name in SNULT.items()},
    }
    official = {
        "TEPS": snapshot(RAW_IDENTITY["TEPS"], "https://www.teps.or.kr/Info/Teps"),
        "SPEAKING": snapshot(RAW_IDENTITY["SPEAKING"], "https://www.teps.or.kr/Info/TepsSpeaking"),
        "SNULT": snapshot(RAW_IDENTITY["SNULT"], "https://www.teps.or.kr/Info/Snult"),
    }
    for qid, (name, issuer, group) in identities.items():
        actual = connection.execute(
            "SELECT name,managing_body,registration_number,status,family FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        if actual != (name, issuer, qid[2:], "등록완료", "private"):
            raise ValueError(f"TEPS/PQI identity mismatch for {qid}: {actual}")
        if qid[2:] not in official[group]:
            raise ValueError(f"TEPS issuer did not list registration number {qid}")


def event(source_id: str, url: str, row: dict, qid: str, name: str) -> dict:
    key = f"{qid}:{row['round']}"
    result = empty_event(f"{source_id}:{key}", source_id, row["line"], name, row)
    result.update(
        source_record_id=key,
        source_record_url=url,
        qualification_id=qid,
        qualification_type="등록민간자격",
        exam_title=f"2027년 제{row['round']}회 {name} 정기시험",
        exam_kind="정기시험",
        round_label=f"제{row['round']}회",
        phase="unspecified",
        phase_raw="정기시험",
        schedule_year="2027",
        schedule_year_basis="official_issuer_calendar_proxy_snapshot",
        registration_start=row["reg_start"],
        registration_end=row["reg_end"],
        online_registration_raw=(
            f"정기 {row['reg_start']}~{row['reg_end']}"
            if qid == TEPS_ID and row["round"] == 423 else
            f"정기 {row['reg_start']}~{row['reg_end']}; "
            f"추가 {row['extra_start']}~{row['extra_end']}"
        ),
        online_registration_start=row["reg_start"],
        online_registration_end=row["reg_end"],
        exam_date_raw=row["exam"],
        exam_start=row["exam"],
        exam_end=row["exam"],
        exam_start_time=row["exam_time"],
        result_date=row["result"],
    )
    return result


def build_events(connection: sqlite3.Connection) -> list[dict]:
    check_identities(connection)
    annual = annual_rows()
    current = current_rows()
    if annual[0]["exam"] != "2027-01-09":
        raise ValueError("TEPS annual/current exam cross-check failed")
    events = [event(SOURCE_ANNUAL, URL_ANNUAL, row, TEPS_ID, TEPS_NAME) for row in annual]
    for qid, name in SPEAKING.items():
        key = "TEPS-S&W" if qid == "P:2009-0184" else "TEPS-Speaking"
        events.append(event(SOURCE_CURRENT, URL_CURRENT, current[key], qid, name))
    for qid, name in SNULT.items():
        events.append(event(SOURCE_CURRENT, URL_CURRENT, current["SNULT"], qid, name))
    if len(events) != 29 or len({item["id"] for item in events}) != 29:
        raise ValueError("TEPS event count/IDs differ from expected 29")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    for item in events:
        conflicts = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? AND source_id<>?",
            (item["qualification_id"], item["exam_start"], item["source_id"]),
        ).fetchall()
        if conflicts:
            raise ValueError(f"TEPS event conflicts with existing event: {conflicts}")
    connection.execute("PRAGMA foreign_keys=ON")
    for source_id, url, path, label in (
        (SOURCE_ANNUAL, URL_ANNUAL, RAW_ANNUAL, "TEPS 2027년 연간 시험일정"),
        (SOURCE_CURRENT, URL_CURRENT, RAW_CURRENT, "TEPS 2027년 현재 시험접수"),
    ):
        subset = [item for item in events if item["source_id"] == source_id]
        with connection:
            upsert_source(connection, {
                "id": source_id, "title": label, "provider": "TEPS관리위원회",
                "source_url": url, "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": SHA[path.name], "rows": len(subset),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id,))
            connection.executemany(INSERT_EVENT, subset)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        events = build_events(connection)
        if args.do_import:
            import_events(connection, events)
    report = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "source_urls": [URL_ANNUAL, URL_CURRENT,
                        "https://www.teps.or.kr/Info/Teps",
                        "https://www.teps.or.kr/Info/TepsSpeaking",
                        "https://www.teps.or.kr/Info/Snult"],
        "raw_sha256": SHA,
        "events_count": len(events),
        "mapped_qualifications": sorted({item["qualification_id"] for item in events}),
        "events": [{field: item[field] for field in
                    ("qualification_id", "qualification_name", "round_label",
                     "registration_start", "registration_end", "exam_start", "result_date")}
                   for item in events],
        "mapping_note": "SNULT only current issuer-listed 2020 registrations for six tested languages; English and older 2009 IDs excluded.",
        "source_conflict": "TEPS round 423 extra-registration end is 2027-06-01 in pinned Jina proxy but 2027-06-08 in the currently indexed official schedule. Its extra-registration range is omitted from display until the issuer's live page can be read directly; regular registration, exam, and result dates agree.",
    }
    (ROOT / "audit_teps_2027_20261203.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "qualifications": len(report["mapped_qualifications"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
