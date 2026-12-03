"""Import specialist-pharmacist and environmental-educator official dates."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_national_second_half_20261125.json"
PHARMACIST_RAW = ROOT / "raw/kshp_specialist_pharmacist_2026_20261125.html"
PHARMACIST_URL = "https://exam.kshp.or.kr/sub/guide/guide_02.asp"
PHARMACIST_SHA = "055335bd50a70b8aedd1175bc47cdb2aedf0e6a023d53c6ff5dccf2f73a67143"
EDUCATOR_RAW = ROOT / "raw/keep_environmental_educator_practical_20261125.html"
EDUCATOR_URL = "https://www.keep.go.kr/license/cmmn/wtstPlace/practical/selectList.do?pageIndex=3"
EDUCATOR_SHA = "360a257bd20d0c12a2371c68daa3c73e1e6d0bc9afc12d03f807b59cfd170092"
EDUCATOR_CUTOFF = "2026-11-25"
VETERINARY_RAW = ROOT / "raw/qia_vet_2027_official_screen_mirror_20261125.webp"
VETERINARY_OFFICIAL_URL = "https://qia.go.kr/bbs/openAdm/viewInfoDataWebAction.do?id=228890&type=4"
VETERINARY_MIRROR_URL = "https://campusdown.com/page/upload/blog/202610/c50-5f12fa9275-n41_gg-h.webp"
VETERINARY_SHA = "d14ee4f95bebc5cf598549fd2a0c2f607e5bfdac7cdae540dfbae0e70d889a99"
ANALYST_RAW = ROOT / "raw/qtest_mcee_2026_24th_oral_search_extract_20261125.txt"
ANALYST_URL = "https://qtest.mcee.go.kr/"
ANALYST_SHA = "ae1fda13589fa2e0579d4e7fb9861cb632eeec07222935886ef3211c312efdbc"
ANALYST_ROUNDS = (
    ("제 1 차", "대기분야", "11.28(토)", "2026-11-28"),
    ("제 2 차", "수질분야", "11.29(일)", "2026-11-29"),
    ("제 3 차", "대기분야", "12.5(토)", "2026-12-05"),
    ("제 4 차", "수질분야", "12.6(일)", "2026-12-06"),
)
EXPECTED_EDUCATOR = {
    "129": ("통영RCE세자트라숲", "2026-12-05"),
    "133": ("원주지속가능발전협의회", "2026-12-05"),
    "132": ("시흥에코센터", "2026-11-28"),
    "131": ("경상남도환경재단", "2026-11-27"),
    "121": ("인천업사이클에코센터", "2026-11-27"),
    "130": ("부산대학교과학교육연구소", "2026-11-28"),
}


def verified_bytes(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Pinned official source changed: {path.name}")
    return data


def pharmacist_event() -> dict:
    html = verified_bytes(PHARMACIST_RAW, PHARMACIST_SHA).decode("euc-kr")
    body = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    for phrase in (
        "2026년도 제4회 전문약사 자격시험 일정",
        "10/16(금)~10/30(금)",
        "12/19(토)",
        "2027. 1/15(금)",
        "경원중학교",
    ):
        if phrase not in body:
            raise ValueError(f"Specialist pharmacist date/identity missing: {phrase}")
    event = empty_event(
        "kshp-specialist-pharmacist-2026:4",
        "kshp-specialist-pharmacist-2026", 1, "전문약사",
        {"official_url": PHARMACIST_URL, "source_sha256": PHARMACIST_SHA,
         "round": "제4회", "candidate_scope": "공식 응시자격 충족자"},
    )
    event.update(
        source_record_id="한국병원약사회:2026:제4회",
        source_record_url=PHARMACIST_URL,
        qualification_id="NP:전문약사", qualification_type="국가전문자격",
        exam_title="2026년도 제4회 전문약사 자격시험",
        exam_kind="자격시험", round_label="제4회",
        phase="written", phase_raw="필기시험",
        schedule_year="2026", schedule_year_basis="official_schedule_page",
        registration_start="2026-10-16", registration_end="2026-10-30",
        exam_date_raw="12/19(토)", exam_start="2026-12-19",
        exam_end="2026-12-19", exam_start_time="15:00",
        exam_location="경원중학교 (서울 서초구)",
        result_date="2027-01-15",
    )
    return event


def educator_events() -> list[dict]:
    html = verified_bytes(EDUCATOR_RAW, EDUCATOR_SHA).decode("utf-8")
    soup = BeautifulSoup(html, "html.parser")
    body = soup.get_text(" ", strip=True)
    if "실기평가를 신청하기 위해서는 실무과정을 수료하여야 합니다." not in body:
        raise ValueError("Environmental educator candidate restriction missing")
    events = []
    seen = set()
    for row in soup.select("table.tbl_data tbody tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        if len(cells) < 9:
            continue
        match = re.search(r"fn_detail\('(\d+)'\)", str(row))
        if not match:
            raise ValueError("Environmental educator record identifier missing")
        record_id = match.group(1)
        if record_id not in EXPECTED_EDUCATOR:
            continue
        if record_id in seen:
            raise ValueError(f"Duplicate official practical exam {record_id}")
        seen.add(record_id)
        grade, region, center, registration, date = cells[:5]
        if grade != "3급" or (center, date) != EXPECTED_EDUCATOR[record_id] or date < EDUCATOR_CUTOFF:
            raise ValueError(f"Environmental educator identity/date changed: {record_id}")
        dates = re.findall(r"\d{4}-\d{2}-\d{2}", registration)
        if len(dates) != 2:
            raise ValueError(f"Unparseable registration dates: {record_id}")
        event = empty_event(
            f"keep-environmental-educator-practical-2026:{record_id}",
            "keep-environmental-educator-practical-2026", len(events) + 1,
            "환경교육사", {"official_url": EDUCATOR_URL, "official_record_id": record_id,
                       "source_sha256": EDUCATOR_SHA, "official_row": cells,
                       "candidate_scope": "실무과정 수료자"},
        )
        event.update(
            source_record_id=f"환경교육사:실기평가:{record_id}",
            source_record_url=EDUCATOR_URL,
            qualification_id="NP:환경교육사", qualification_type="국가전문자격",
            exam_title="2026년 환경교육사 3급 실기평가 (실무과정 수료자 대상)",
            exam_kind="실기평가", round_label=f"3급, {center}",
            phase="practical", phase_raw="실기평가",
            schedule_year="2026", schedule_year_basis="official_exam_registration_page",
            registration_start=dates[0], registration_end=dates[1],
            exam_date_raw=date, exam_start=date, exam_end=date,
            exam_location=f"{region} {center}",
        )
        events.append(event)
    if seen != set(EXPECTED_EDUCATOR):
        raise ValueError(f"Missing official practical exams: {set(EXPECTED_EDUCATOR)-seen}")
    return events


def veterinary_event() -> dict:
    # The official QIA page returned HTTP 403 during collection. The pinned
    # photograph of that exact official notice visibly contains the exam date,
    # time, location, notice number, and title. Registration/result dates are
    # intentionally omitted because they are not visible in this source.
    verified_bytes(VETERINARY_RAW, VETERINARY_SHA)
    event = empty_event(
        "qia-veterinary-2027:71", "qia-veterinary-2027", 1, "수의사",
        {"official_url": VETERINARY_OFFICIAL_URL,
         "official_notice": "농림축산검역본부 공고 제2026-325호",
         "mirror_screenshot_url": VETERINARY_MIRROR_URL,
         "screenshot_sha256": VETERINARY_SHA,
         "provenance": "Official QIA notice screenshot; source page HTTP 403 to automated client"},
    )
    event.update(
        source_record_id="농림축산검역본부:2026-325",
        source_record_url=VETERINARY_OFFICIAL_URL,
        qualification_id="NP:수의사", qualification_type="국가전문자격",
        exam_title="2027년도 제71회 수의사국가시험",
        exam_kind="국가시험", round_label="제71회",
        phase="unspecified", phase_raw="국가시험",
        schedule_year="2027", schedule_year_basis="official_notice_screen_mirror",
        exam_date_raw="2027. 1. 15.(금) 09:00~16:30",
        exam_start="2027-01-15", exam_end="2027-01-15",
        exam_start_time="09:00",
        exam_location="가락중학교 (서울특별시 송파구 송이로 45)",
    )
    return event


def analyst_events() -> list[dict]:
    # The government's qtest host serves HTTP 400 to this client. This pinned
    # extract is from a search index of the exact official announcement, not a
    # separately published third-party calendar.
    body = verified_bytes(ANALYST_RAW, ANALYST_SHA).decode("utf-8")
    for phrase in ("제24회 환경측정분석사 검정 구술형 실기 시험", "실기시험 작업형",
                   "`26. 11. 28(토). ~ 12. 6(일).", "`27. 1. 28.(목)."):
        if phrase not in body:
            raise ValueError(f"Environmental analyst official extract missing {phrase}")
    events = []
    for index, (round_text, field, raw_date, date) in enumerate(ANALYST_ROUNDS, 1):
        if not any(round_text in line and field in line and raw_date in line
                   for line in body.splitlines()):
            raise ValueError(f"Environmental analyst round changed: {round_text}")
        event = empty_event(
            f"qtest-environment-analyst-2026-24-oral:{index}",
            "qtest-environment-analyst-2026-24-oral", index,
            "환경측정분석사",
            {"official_url": ANALYST_URL, "source_sha256": ANALYST_SHA,
             "search_index_extract": True, "field": field,
             "candidate_scope": "실기시험 작업형 1~6차 응시자"},
        )
        event.update(
            source_record_id=f"국립환경인재개발원:제24회:구술형:{index}",
            source_record_url=ANALYST_URL,
            qualification_id="NP:환경측정분석사", qualification_type="국가전문자격",
            exam_title="2026년 제24회 환경측정분석사 구술형 실기시험 (작업형 응시자 대상)",
            exam_kind="구술형 실기검정", round_label=f"제24회 {field} {index}차",
            phase="practical", phase_raw="구술형 실기시험",
            schedule_year="2026", schedule_year_basis="official_notice_search_index_extract",
            exam_date_raw=raw_date, exam_start=date, exam_end=date,
            exam_start_time="11:30", exam_location="국립환경인재개발원 구술시험장",
            result_date="2027-01-28",
        )
        events.append(event)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    events = [pharmacist_event(), *educator_events(), veterinary_event(), *analyst_events()]
    sources = [
        {"id": "kshp-specialist-pharmacist-2026",
         "title": "2026년도 제4회 전문약사 자격시험 일정",
         "provider": "한국병원약사회", "source_url": PHARMACIST_URL,
         "raw_path": str(PHARMACIST_RAW.relative_to(ROOT)).replace("\\", "/"),
         "source_modified_at": None, "sha256": PHARMACIST_SHA, "rows": 1},
        {"id": "keep-environmental-educator-practical-2026",
         "title": "2026년 환경교육사 3급 실기평가 신청 목록",
         "provider": "국가환경교육센터", "source_url": EDUCATOR_URL,
         "raw_path": str(EDUCATOR_RAW.relative_to(ROOT)).replace("\\", "/"),
         "source_modified_at": None, "sha256": EDUCATOR_SHA, "rows": 6},
        {"id": "qia-veterinary-2027",
         "title": "2027년도 제71회 수의사국가시험 시행 공고 (공식 화면 사진 보관)",
         "provider": "농림축산검역본부", "source_url": VETERINARY_OFFICIAL_URL,
         "raw_path": str(VETERINARY_RAW.relative_to(ROOT)).replace("\\", "/"),
         "source_modified_at": "2026-10-16", "sha256": VETERINARY_SHA, "rows": 1},
        {"id": "qtest-environment-analyst-2026-24-oral",
         "title": "제24회 환경측정분석사 검정 구술형 실기 시험 응시자 명단 및 일시 공지 (공식 검색 추출 보관)",
         "provider": "국립환경인재개발원", "source_url": ANALYST_URL,
         "raw_path": str(ANALYST_RAW.relative_to(ROOT)).replace("\\", "/"),
         "source_modified_at": "2026-10-22", "sha256": ANALYST_SHA, "rows": 4},
    ]
    now = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for name, qid in (("전문약사", "NP:전문약사"), ("환경교육사", "NP:환경교육사"), ("수의사", "NP:수의사"), ("환경측정분석사", "NP:환경측정분석사")):
                if connection.execute("SELECT name FROM qualification WHERE id=?", (qid,)).fetchone() != (name,):
                    raise ValueError(f"Catalog qualification identity changed: {qid}")
            with connection:
                for source in sources:
                    upsert_source(connection, {**source, "retrieved_at_kst": now})
                    connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["id"],))
                connection.executemany(INSERT_EVENT, events)
    report = {
        "checked_at_kst": now,
        "scope": "National professional missing names 56-110, targeted official-source findings",
        "sources": [{key: source[key] for key in ("id", "source_url", "raw_path", "sha256", "rows")}
                    for source in sources],
        "events": [{key: event[key] for key in ("id", "qualification_id", "round_label",
                                              "exam_start", "registration_start", "registration_end")}
                   for event in events],
        "limitation": "Environmental educator practical exams require prior practical-course completion; this is not an open exam for every applicant. Specialist pharmacist also has statutory eligibility requirements. The QIA official notice page returned HTTP 403, so its exam date was manually verified from a pinned screenshot of the official notice; registration and result dates were left blank. The environmental analyst government host returned HTTP 400, so four exact dates were verified from a pinned search-index extract of the official notice. Those oral dates are only for existing practical-work candidates.",
        "applied": args.apply,
    }
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "qualifications": 4, "applied": args.apply}, ensure_ascii=False))


if __name__ == "__main__":
    main()
