"""Import one confirmed AI활용능력/AI상식 round from the KAIT 2026 table.

The default command validates sources and the catalog without writing. Use
--import only after reviewing the audit. The 2027 KAIT PDF contains an
on-request policy for AI상식, not fixed 2027 exam dates.
"""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from bs4 import BeautifulSoup
import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_kait_ai_common_2026_dec_agent.json"
QID = "P:2024-002660"
ISSUER = "사단법인 한국정보통신진흥협회"
SCHEDULE_URL = "https://www.ihd.or.kr/guidecert11.do"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=115533"
NOTICE_URL = "https://www.ihd.or.kr/noticeview.do?board_no=6144"
SOURCE_ID = "kait-ai-common-2026-2612-20261206"
WEEKDAYS = "월화수목금토일"
DATE = re.compile(r"(?:['’‘](\d{2})\.)?(\d{2})\.(\d{2})\.\(([월화수목금토일])\)")


def frozen_bytes(source: dict) -> bytes:
    body = (ROOT / source["raw_path"]).read_bytes()
    if len(body) != source["bytes"] or hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Frozen official source changed: {source['raw_path']}")
    return body


def dated(raw: str, year: int) -> str:
    match = DATE.fullmatch(raw.strip())
    if not match:
        raise ValueError(f"Unexpected KAIT date: {raw!r}")
    actual_year = 2000 + int(match[1]) if match[1] else year
    parsed = date(actual_year, int(match[2]), int(match[3]))
    if WEEKDAYS[parsed.weekday()] != match[4]:
        raise ValueError(f"KAIT weekday mismatch: {raw!r}")
    return parsed.isoformat()


def schedule_round(html: bytes) -> dict:
    soup = BeautifulSoup(html.decode("utf-8"), "html.parser")
    table = next((table for table in soup.select("table")
                  if "정기검정 일정" in table.get_text(" ", strip=True)
                  and "AI상식" in table.get_text(" ", strip=True)), None)
    if table is None:
        raise ValueError("KAIT AI활용능력 annual table is missing")
    rows = table.select("tbody tr")
    head = [cell.get_text(" ", strip=True) for cell in rows[0].find_all("td", recursive=False)]
    if head[:3] != ["AI상식", "-", "2602회"] or rows[0].find("td").get("rowspan") != "6":
        raise ValueError("AI상식 grade/rowspan changed; avoid assigning another category's dates")
    values = [[cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False)]
              for row in rows[:6]]
    if [row[0] for row in values[1:]] != ["2604회", "2606회", "2608회", "2610회", "2612회"]:
        raise ValueError("AI상식 2026 rounds changed")
    official = values[5]
    if len(official) != 4:
        raise ValueError("Unexpected KAIT 2612 row")
    period = official[1].split(" ~ ")
    if len(period) != 2:
        raise ValueError("Unexpected KAIT registration range")
    return {
        "round": official[0],
        "registration_start": dated(period[0], 2026),
        "registration_end": dated(period[1], 2026),
        "exam_date": dated(official[2], 2026),
        "result_date": dated(official[3], 2026),
        "official_cells": official,
    }


def pqi_acquisition(html: bytes) -> dict:
    text = BeautifulSoup(html.decode("utf-8"), "html.parser").get_text(" ", strip=True)
    identity = "자격명 AI활용능력/AI상식 (AI Ability Test) 자격발급기관 " + ISSUER
    if identity not in text or "등록번호 2024-002660" not in text or "자격정보 단일등급" not in text:
        raise ValueError("PQI AI상식 registration, issuer or grade changed")
    if not re.search(r"2024\s+단일등급\s+3\s+404\s+228\s+222", text):
        raise ValueError("PQI 2024 acquisitions changed")
    if not re.search(r"2025\s+단일등급\s+6\s+488\s+403\s+382", text):
        raise ValueError("PQI 2025 acquisitions changed")
    return {"reported_acquisitions_by_year": {"2024": 222, "2025": 382},
            "known_2024_2025_sum": 604,
            "lifetime_unique_over_1000_proven": False}


def notice_policy(pdf: bytes) -> str:
    document = fitz.open(stream=pdf, filetype="pdf")
    if len(document) != 2 or "2027년 KAIT 자격검정 운영일정" not in document[0].get_text():
        raise ValueError("Unexpected 2027 KAIT PDF")
    page = " ".join(document[1].get_text().split())
    policy = ("AI활용능력 시험은 AI상식, 프로그래밍, 서비스기획 종목은 "
              "검정을 원하는 기관이나 단체에서 요청 시 수시검정으로 진행")
    if policy not in page:
        raise ValueError("2027 AI상식 on-request policy is missing")
    before_note = page.split("※ AI활용능력 시험은", 1)[0]
    if "AI상식" in before_note:
        raise ValueError("2027 AI상식 has a table row; recheck fixed dates")
    return policy


def checked_audit() -> tuple[dict, dict]:
    audit = json.loads(AUDIT.read_text("utf-8"))
    if (audit["qualification_id"], audit["qualification_name"], audit["grade"],
            audit["issuer"], audit["registration_number"], audit["accreditation"]) != (
            QID, "AI활용능력/AI상식", "단일등급", ISSUER, QID[2:], "등록 민간자격"):
        raise ValueError("Wrong AI상식 registration identity")
    for key, url in (("issuer_schedule", SCHEDULE_URL),
                     ("pqi_source", PQI_URL), ("issuer_2027_notice", NOTICE_URL)):
        if audit[key]["url"] != url:
            raise ValueError(f"Wrong source URL: {key}")
    round_ = schedule_round(frozen_bytes(audit["issuer_schedule"]))
    if round_ != audit["official_2026_round"]:
        raise ValueError("KAIT 2612 dates differ from audit")
    official_pqi = pqi_acquisition(frozen_bytes(audit["pqi_source"]))
    for key, value in official_pqi.items():
        if audit["pqi_acquisition_evidence"][key] != value:
            raise ValueError("PQI count differs from audit")
    notice_policy(frozen_bytes(audit["issuer_2027_notice"]))
    prior = json.loads((ROOT / audit["prior_audit"]["path"]).read_text("utf-8"))
    prior_candidate = next(x for x in prior["deferred_ai_candidates"]
                           if x["qualification_id"] == QID)
    if prior_candidate["decision"] != audit["prior_audit"]["prior_decision"]:
        raise ValueError("Earlier AI상식 deferral changed")
    return audit, round_


def make_event(round_: dict) -> dict:
    event = empty_event(
        f"{SOURCE_ID}:{QID[2:]}:2612", SOURCE_ID, 6, "AI활용능력/AI상식",
        {"official_cells": round_["official_cells"],
         "registration_number": QID[2:], "grade": "단일등급"},
    )
    event.update(
        source_record_id="AI상식:2612회",
        source_record_url=SCHEDULE_URL,
        qualification_id=QID,
        qualification_type="등록민간자격",
        exam_title="2026년 2612회 AI활용능력 AI상식 시험",
        exam_kind="정기검정",
        round_label="2612회",
        phase="unspecified",
        phase_raw="AI상식",
        schedule_year="2026",
        schedule_year_basis="official_issuer_calendar",
        registration_start=round_["registration_start"],
        registration_end=round_["registration_end"],
        exam_date_raw=round_["official_cells"][2],
        exam_start=round_["exam_date"],
        exam_end=round_["exam_date"],
        result_date=round_["result_date"],
    )
    return event


def verify_catalog(connection: sqlite3.Connection, event: dict) -> None:
    identity = connection.execute(
        "SELECT name,grade,managing_body,status,registration_number,accredited,grade_accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if tuple(identity or ()) != ("AI활용능력/AI상식", "단일등급", ISSUER, "등록완료", QID[2:], "등록", "N"):
        raise ValueError(f"Catalog identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"AI상식 round already saved by another source: {duplicate[0]}")


def import_event(connection: sqlite3.Connection, audit: dict, event: dict) -> None:
    verify_catalog(connection, event)
    connection.execute("PRAGMA foreign_keys=ON")
    source = audit["issuer_schedule"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "KAIT AI활용능력 AI상식 2026년 정기검정 일정",
            "provider": ISSUER,
            "source_url": SCHEDULE_URL,
            "raw_path": source["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("AI상식 import violates catalog foreign keys")
    saved = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    if saved != 1:
        raise ValueError(f"Expected one AI상식 round, got {saved}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, round_ = checked_audit()
    event = make_event(round_)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            import_event(connection, audit, event)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection, event)
    print(json.dumps({
        "imported": args.do_import, "qualification_id": QID,
        "exam_date": event["exam_start"], "result_date": event["result_date"],
        "cumulative_unique_over_1000_proven": False,
        "2027_mode": "institution_or_group_request_only_no_fixed_date",
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
