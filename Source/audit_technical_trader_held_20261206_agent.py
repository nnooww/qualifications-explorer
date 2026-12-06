"""Audit official 기술거래사 sources; exact exam dates remain unavailable."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
QID = "NP:기술거래사"
SOURCES = {
    "holders": (
        "https://kttaa.or.kr/index.php?hCode=INTRO_01_05",
        "kttaa_technical_trader_holders_20261206_agent.html",
        "293cd01c5e25158542a242fed8fcedffaf82f1c3ed34c1c07625052119836026",
    ),
    "notice": (
        "https://kttaa.or.kr/index.php?bo_idx=1&hCode=BOARD&idx=372&page=view",
        "kttaa_technical_trader_notice_20261206_agent.html",
        "a1fdf2e04ca76fbc467a063c2025587d04897309277ca49e8941011731e41983",
    ),
    "training": (
        "https://www.kttaa.or.kr/index.php?hCode=INFO_02_03",
        "kttaa_technical_trader_training_20261206_agent.html",
        "5d65774264f5d1af502239021ac4cd017935a4575d2c36669c678f5de5a12d31",
    ),
    "notice_list": (
        "https://kttaa.or.kr/index.php?bo_idx=1&bo_rows=&hCode=BOARD&pg=1&sfc=&sfl=&stx=",
        "kttaa_technical_trader_notice_list_20261206_agent.html",
        "b145affdf4c7344ac643b04f71b3a79f06f561f00bf89ff5f5d00f1051428f65",
    ),
    "training_application": (
        "https://edukttaa.or.kr/index.php?hCode=TRAINING_INSERT",
        "kttaa_technical_trader_training_application_20261206_agent.html",
        "0c634bac7c631e831d1100961f2fa534e57c96c26d3eaf418126f98d8e13ffe7",
    ),
    "calendar_hwp": (
        "https://kttaa.or.kr/NFUpload/nfupload_down.php?name=%EB%B6%99%EC%9E%845.+2026%EB%85%84+%EA%B8%B0%EC%88%A0%EA%B1%B0%EB%9E%98%EC%82%AC+%EB%93%B1%EB%A1%9D%EC%8B%A0%EC%B2%AD+%EB%B0%8F+%EA%B5%90%EC%9C%A1+%EC%9D%BC%EC%A0%95%ED%91%9C.hwp&tmp_name=1794412763_66badb3f.hwp",
        "kttaa_technical_trader_calendar_2026_20261206_agent.hwp",
        "de57a74323a0f50373bebc75e0db355f32f13e5fcb2c5a81a6f8cdab93a0ff48",
    ),
}
CALENDAR_HTML = (
    "kttaa_technical_trader_calendar_2026_20261206_agent.html",
    "cca25f2019e42813248cdc44033a10b08d0a124334a15d277d0cb96d7f5e0da9",
)


def verified_bytes(filename: str, expected_sha: str) -> bytes:
    content = (RAW / filename).read_bytes()
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected_sha:
        raise ValueError(f"Source changed: {filename}: {actual}")
    return content


def text_of(content: bytes) -> str:
    return " ".join(BeautifulSoup(content, "html.parser").stripped_strings)


def validate() -> dict:
    pages = {key: text_of(verified_bytes(filename, sha))
             for key, (_, filename, sha) in SOURCES.items() if filename.endswith(".html")}
    verified_bytes(SOURCES["calendar_hwp"][1], SOURCES["calendar_hwp"][2])
    calendar = BeautifulSoup(verified_bytes(*CALENDAR_HTML), "html.parser")
    holders = BeautifulSoup(
        verified_bytes(SOURCES["holders"][1], SOURCES["holders"][2]), "html.parser"
    )
    cumulative_rows = [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
        for table in holders.find_all("table") for row in table.find_all("tr")
        if "7,722" in row.get_text()
    ]
    if len(cumulative_rows) != 1 or cumulative_rows[0][0] != "등록" or cumulative_rows[0][-1] != "7,722":
        raise ValueError("Official cumulative registrant table changed")
    if "기술거래사 누적등록자" not in pages["holders"]:
        raise ValueError("Cumulative table heading changed")
    if "2026년도 기술거래사 등록신청 공고" not in pages["notice"]:
        raise ValueError("Official 2026 registration notice changed")
    if "2026. 3. 31." not in pages["notice"] or "2026. 4. 29." not in pages["notice"]:
        raise ValueError("Registration window changed")
    if "수료시험" not in pages["training"] or "40시간 이상" not in pages["training"]:
        raise ValueError("Training and completion exam policy changed")
    if "2026년 기술거래사 등록교육" not in pages["training_application"]:
        raise ValueError("Official education sign-up page changed")
    if "2027" in pages["notice_list"]:
        raise ValueError("The sampled newest notice page now mentions 2027; recheck")
    calendar_rows = [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
        for table in calendar.find_all("table") for row in table.find_all("tr")
    ]
    main_exam = next((row for row in calendar_rows if row and row[0] == "등록교육 시험"), None)
    retest = next((row for row in calendar_rows if row and row[0] == "등록교육 재시험"), None)
    if not main_exam or "오프라인 교육 다음 주" not in " ".join(main_exam):
        raise ValueError("Main exam date description changed")
    if not retest or "11. 5." not in " ".join(retest):
        raise ValueError("Retest row changed")
    return {
        "qualification_id": QID,
        "cumulative_registrants_as_of_2025_12": 7722,
        "cumulative_count_directly_stated": True,
        "main_exam_date_exactly_published_in_calendar": False,
        "main_exam_calendar_entry": main_exam,
        "retest_calendar_entry": retest,
        "retest_is_not_first_time_exam": True,
        "2027_registration_notice_on_latest_board_page": False,
        "eligible_main_exam_events": 0,
        "eligible_retest_events": 1,
    }


def main() -> None:
    finding = validate()
    checked = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    audit = {
        "checked_at_kst": checked,
        "finding": finding,
        "sources": {
            key: {"url": url, "raw_path": f"raw/{filename}", "sha256": sha}
            for key, (url, filename, sha) in SOURCES.items()
        },
        "derived_calendar_html": {
            "raw_path": f"raw/{CALENDAR_HTML[0]}", "sha256": CALENDAR_HTML[1],
            "method": "hwp5html conversion of the official HWP; the HWP is the authoritative source",
        },
        "decision": "hold_main_exam_import_no_exact_date; retest_date_is_independently_importable",
        "limitation": "The newest public notice list page was checked as a snapshot; trainee-specific exam details could exist behind login or in later notices.",
        "future_date_inferred": False,
    }
    note = {
        "checked_at_kst": checked,
        "scope": "한국기술거래사회 최신 공지 목록 첫 페이지와 2026 등록 공고·첨부 일정표 확인. 후속 공고가 나오면 재확인 필요",
        "by_qualification": {
            QID: {
                "url": SOURCES["notice"][0], "label": "공식 출처", "kind": "official_notice",
                "note": "2026년 기술거래사 등록 신청은 3월 31일~4월 29일이었으며, 등록교육 수료시험 날짜는 공식 일정표에 '오프라인 교육 다음 주'로만 적혀 있습니다. 2027년 신규 등록·시험 공고는 확인한 최신 공지 목록에 없습니다. 일정표의 2027년 1월 4일은 2026년 교육생 등록일입니다.",
                "status_label": "일정 공개 안됨",
            }
        },
    }
    (ROOT / "audit_technical_trader_held_20261206_agent.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "source_note_technical_trader_2027_unpublished_20261206_agent.json").write_text(
        json.dumps(note, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(finding, ensure_ascii=True))


if __name__ == "__main__":
    main()
