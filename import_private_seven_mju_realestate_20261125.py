"""Import a future private exam only when MJU's exact registration is verified."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw/private_seven_mju_realestate_20261125.html"
AUDIT = ROOT / "audit_private_seven_mju_realestate_20261125.json"
URL = "https://gsre.mju.ac.kr/gsre/12540/subview.do"
SHA256 = "e9cb9553c94c9615dc286eae02074d13b75bde3fde492966a546199948352407"
SOURCE_ID = "mju-realestate-planner-2027-1"
QUALIFICATION_ID = "P:2026-000888"


def verified_event() -> dict:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Pinned MJU notice changed")
    body = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    for phrase in (
        "부동산자산관리플래너", "2026-000888", "운영 및 발급기관: 명지대학교",
        "원서접수: 2026. 11. 16.(월)~11. 30.(월)",
        "필기시험: 2027. 1. 16.(토)",
        "최종 합격자 발표: 2027. 2. 4.(목)",
    ):
        if phrase not in body:
            raise ValueError(f"MJU notice identity/date missing: {phrase}")
    event = empty_event(
        f"{SOURCE_ID}:written", SOURCE_ID, 1, "부동산자산관리플래너",
        {
            "official_url": URL,
            "source_sha256": SHA256,
            "registration_number": "2026-000888",
            "candidate_scope": "명지대학교 부동산학 석사·박사과정 수료자와 응시학기 수료예정자 등 공식 응시자격 충족자",
            "source_warning": "같은 페이지에 합격기준 70점/80점이 서로 다르게 적혀 있어 점수 기준은 저장하지 않음",
        },
    )
    event.update(
        source_record_id="명지대학교:부동산자산관리플래너:2027-01-16",
        source_record_url=URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title="부동산자산관리플래너 2027년 1월 필기시험",
        exam_kind="민간자격시험",
        phase="written",
        phase_raw="필기시험",
        schedule_year="2027",
        schedule_year_basis="official_qualification_notice",
        registration_start="2026-11-16",
        registration_end="2026-11-30",
        exam_date_raw="2027. 1. 16.(토)",
        exam_start="2027-01-16",
        exam_end="2027-01-16",
        result_date="2027-02-04",
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    event = verified_event()
    now = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    source = {
        "id": SOURCE_ID,
        "title": "명지대학교 부동산자산관리플래너 자격시험 안내",
        "provider": "명지대학교 부동산대학원",
        "source_url": URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "source_modified_at": None,
        "sha256": SHA256,
        "rows": 1,
        "retrieved_at_kst": now,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            actual = connection.execute(
                "SELECT name, managing_body, registration_number, status "
                "FROM qualification WHERE id=?", (QUALIFICATION_ID,)
            ).fetchone()
            expected = ("부동산자산관리플래너", "명지대학교", "2026-000888", "등록완료")
            if actual != expected:
                raise ValueError(f"Current PQI catalog identity changed: {actual!r}")
            with connection:
                upsert_source(connection, source)
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.execute(INSERT_EVENT, event)
    report = {
        "checked_at_kst": now,
        "applied": args.apply,
        "source": source,
        "event": {k: event[k] for k in (
            "id", "qualification_id", "registration_start", "registration_end",
            "exam_start", "result_date", "phase")},
        "caveat": "Only this exact registration is imported. The university-wide future-education exam date cannot be projected onto other MJU qualifications. This page contradicts itself about the passing score, which is omitted.",
    }
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": 1, "qualifications": 1, "applied": args.apply}, ensure_ascii=False))


if __name__ == "__main__":
    main()
