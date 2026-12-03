"""Import exact-name craft exam days from HANC's official December 2026 poster."""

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
NOTICE = ROOT / "raw" / "hanc_2026_q4_notice_20261125.html"
POSTER = ROOT / "raw" / "hanc_2026_q4_schedule_20261125.jpg"
AUDIT = ROOT / "audit_hanc_q4_2026.json"
NOTICE_SHA = "b4c1f5a7eb23751b53b3b9aff3805915046f214fcd027426269a8b0fc173ff14"
POSTER_SHA = "791ed6b6d0cc86fd2dff7ebef1b1b434fa9a129e1a5af2c904863b401ddcd6b1"
NOTICE_URL = "http://hanc.co.kr/service/bbs/board.php?bo_table=c_notice&wr_id=63"
POSTER_URL = "http://hanc.co.kr/service/data/editor/2607/thumb-c4f90bbb074df4dfc33b31f7d307e9e6_1785216593_8333_835x1181.jpg"
SOURCE_ID = "hanc-craft-dec-2026"
ISSUER = "(사)한국문화센터연합회"
AS_OF = date(2026, 11, 25)

# The poster does not print PQI registration numbers or grades. Use only its
# exact named subject and the single current registration of this issuer.
SUBJECTS = {
    "2026-12-05": [
        ("민화", "공예(민화)"),
        ("우드버닝아트", "공예(우드버닝아트)"),
        ("천아트", "공예(천아트)"),
        ("어반스케치", "어반스케치"),
        ("패션페인팅", "공예(패션페인팅)"),
        ("수채화", "수채화"),
        ("수묵화", "수묵화"),
        ("현대민화", "현대민화"),
        ("포크아트", "공예(포크아트)"),
        ("톨페인팅", "공예(톨페인팅)"),
        ("쉐비페인팅", "공예(쉐비페인팅)"),
        ("팝아트", "팝아트"),
        ("냅킨공예", "공예(냅킨공예)"),
        ("아동미술", "공예(아동미술)"),
        ("스컬프쳐페인팅아트", "스컬프쳐페인팅아트"),
        ("캘리그라피", "공예(캘리그라피)"),
        ("수채캘리그라피", "수채캘리그라피"),
    ],
    "2026-12-12": [
        ("은점토", "공예(은점토)"),
        ("칠보공예", "공예(칠보공예)"),
        ("비즈공예", "비즈공예"),
        ("레진아트", "공예(레진아트)"),
        ("슈링크아트", "공예(슈링크아트)"),
        ("클레이아트", "공예(클레이아트)"),
        ("리본아트", "공예(리본아트)"),
        ("한지공예", "공예(한지공예)"),
        ("종이접기", "공예(종이접기)"),
        ("풍선아트", "공예(풍선아트)"),
        ("페이퍼플라워", "페이퍼플라워"),
        ("수제화장품", "수제화장품"),
        ("아로마캔들", "아로마캔들"),
    ],
}
EXCLUDED_POSTER_SUBJECTS = {
    "POP": "PQI name adds 예쁜손글씨; exact identity is not established by the poster",
    "초크아트": "PQI spelling 쵸크아트 differs",
    "보테니컬아트": "PQI spelling 보태니컬아트 differs",
    "미니어처공예": "PQI spelling 미니어쳐 differs",
    "선물&보자기포장": "poster combines two PQI registrations",
    "커스텀풍선아트": "PQI name is 커스텀아트풍선, not exact",
    "수제비누": "PQI name is 천연비누, not exact",
    "12월 19일 경상권 시험": "poster does not list eligible subjects or grades",
}


def validate_raw() -> None:
    for path, expected in ((NOTICE, NOTICE_SHA), (POSTER, POSTER_SHA)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Pinned official source changed: {path}")
    page = BeautifulSoup(NOTICE.read_text(encoding="utf-8"), "html.parser")
    heading = page.get_text(" ", strip=True)
    if "2026년 10월, 11월, 12월 서울/경상 시험일정안내" not in heading:
        raise ValueError("HANC notice year and quarter changed")
    if POSTER_URL not in NOTICE.read_text(encoding="utf-8"):
        raise ValueError("Pinned poster no longer belongs to the official notice")


def build_events(connection: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    events = []
    matches = []
    for exam_day, subjects in SUBJECTS.items():
        if date.fromisoformat(exam_day) < AS_OF:
            raise ValueError("Historic date in forward import")
        for subject, name in subjects:
            rows = connection.execute(
                "SELECT id,registration_number,name,grade,status FROM qualification "
                "WHERE family='private' AND managing_body=? AND name=?", (ISSUER, name)
            ).fetchall()
            if len(rows) != 1 or rows[0]["status"] != "등록완료":
                raise ValueError(f"PQI exact issuer/name match failed for {subject}: {rows!r}")
            row = dict(rows[0])
            record = f"{row['registration_number']}:{exam_day}"
            event = empty_event(f"{SOURCE_ID}:{record}", SOURCE_ID, len(events) + 1, name,
                                {"official_poster_subject": subject, "exam_day": exam_day})
            event.update(
                source_record_id=record,
                source_record_url=NOTICE_URL,
                qualification_id=row["id"],
                qualification_type="등록민간자격",
                exam_title=(f"한국문화센터연합회 {subject} 시험 "
                            "(공고에 등급 및 시험시간 미기재, 응시 가능 여부 확인)"),
                exam_kind="자격검정",
                phase="unspecified",
                phase_raw="공고에 필기 및 실기 단계 미구분",
                schedule_year="2026",
                schedule_year_basis="issuer_2026_q4_poster",
                exam_date_raw=f"2026년 12월 {int(exam_day[-2:])}일",
                exam_start=exam_day,
                exam_end=exam_day,
            )
            events.append(event)
            matches.append({"date": exam_day, "poster_subject": subject, **row})
    return events, matches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    validate_raw()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        events, matches = build_events(connection)
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "한국문화센터연합회 2026년 10~12월 서울/경상 시험일정",
                    "provider": ISSUER,
                    "source_url": NOTICE_URL,
                    "raw_path": str(POSTER.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-07-28",
                    "sha256": POSTER_SHA,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
            actual = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0]
            if actual != len(events):
                raise ValueError(f"Expected {len(events)} HANC events, found {actual}")
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "notice_url": NOTICE_URL,
        "poster_url": POSTER_URL,
        "notice_sha256": NOTICE_SHA,
        "poster_sha256": POSTER_SHA,
        "issuer": ISSUER,
        "imported": args.do_import,
        "exactly_matched_current_registrations": len(matches),
        "events": matches,
        "excluded_poster_subjects": EXCLUDED_POSTER_SUBJECTS,
        "limitation": ("Poster omits PQI registration and grade. Each named subject was linked only "
                       "to the sole current registration of the same issuer and exact name. "
                       "Applicants must confirm grade, time, branch and eligibility."),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
