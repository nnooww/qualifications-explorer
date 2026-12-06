"""Import two completed 2026 national-professional exam cycles from official notices.

The default command only validates the archived sources and writes an audit.
Pass --import to add the events to a selected catalog. No 2027 date is inferred
from these past cycles.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup
import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
AUDIT = ROOT / "audit_national_zero_event_2026_20261206_agent.json"
STAGE_HTML = RAW / "ntok_stage_exam_calendar_2026_20261206_agent.html"
CUSTOMS_HWP = RAW / "customs_bonded_exam_notice_2026_20261206_agent.hwp"
CUSTOMS_NOTICE_HTML = RAW / "customs_bonded_exam_notice_2026_20261206_agent.html"
CUSTOMS_RESULT_HTML = RAW / "customs_bonded_result_2026_20261206_agent.html"
STAGE_STATS_HTML = RAW / "ntok_stage_output_stats_2025_20261206_agent.html"
STAGE_HOLDER_PDF = RAW / "ntok_stage_70years_holder_2018_20261206_agent.pdf"
STAGE_URL = "https://www.ntok.go.kr/staff/examguide/examschedule"
CUSTOMS_URL = "https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do?bbsId=1364&mi=2895&nttSn=10159866&nttSnUrl=74f6f6742f6801c26f4e542e63ee976a"
CUSTOMS_ATTACHMENT_URL = "https://www.customs.go.kr/common/nttFileDownload.do?fileKey=838e20f64d4ab0dc6bdc0e76fe2d7632"
CUSTOMS_RESULT_URL = "https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do?bbsId=1362&mi=2891&nttSn=10173424&nttSnUrl=f15fd34f1078e6751a9bd8c99c31b2d4"
STAGE_STATS_URL = "https://www.index.go.kr/unity/potal/main/EachDtlPageDetail.do?idx_cd=1636"
STAGE_HOLDER_URL = "https://www.ntok.go.kr/upload/common/2025/doc_c87be068-bd14-43e5-9dbd-eb7dcab1d7481741824620848.pdf#page=838"
STAGE_SOURCE = "ntok-stage-professional-2026-round28-agent"
CUSTOMS_SOURCE = "customs-bonded-officer-2026-agent"
KST = timezone(timedelta(hours=9))
EXPECTED_SHA256 = {
    STAGE_HTML: "d2b7bbced162dd786ccdcbffbe05ed05f473e9993f318f40cac0c1a65277554a",
    CUSTOMS_HWP: "88e5e3ab3fadd7ee0dbcdf25aac0b33781abe9f09cc20ab71f2bc0fc1a44ed6e",
    CUSTOMS_NOTICE_HTML: "9ebe7679ee312f2c82216c7f6fb85adceefcbaec5c6a98045f4d3ef1dc848d06",
    CUSTOMS_RESULT_HTML: "c764e4f854c1c5adf8cdb3536ce6824de3f483d24d187c69a0e95d2cf9b3ef7b",
    STAGE_STATS_HTML: "f8f2c1c3858ebd53db2307b5774c9395758963140de5e52be54ab6a27fccbff0",
    STAGE_HOLDER_PDF: "48754ee81c4eac4ab87cc5ce7239d6a27e5aa1bec1f7803fba3f16b4692ffa36",
}
EXPECTED_STAGE_DATES = {
    "written": ("2026-04-27", "2026-05-01", "2026-05-31", "2026-06-19"),
    "practical_registration": ("2026-06-22", "2026-06-26"),
    "practical_result": "2026-08-26",
    "무대조명": {3: "2026-07-28", 2: "2026-07-29", 1: "2026-07-30"},
    "무대음향": {3: "2026-08-03", 2: "2026-08-04", 1: "2026-08-05"},
    "무대기계": {3: "2026-08-11", 2: "2026-08-12", 1: "2026-08-13"},
}
EXPECTED_CUSTOMS_DATES = (
    "2026-04-06", "2026-04-17", "2026-07-04", "2026-08-12"
)


def verify_snapshots() -> None:
    for path, expected in EXPECTED_SHA256.items():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected:
            raise ValueError(f"Official snapshot changed: {path.name}: {digest}")


def iso(month: str, day: str) -> str:
    return date(2026, int(month), int(day)).isoformat()


def registration(text: str) -> tuple[str, str, str]:
    match = re.search(
        r"2026년\s*(\d{2})\.(\d{2})\.\([^)]+\)\s*(\d{2}:\d{2})\s*~\s*"
        r"(\d{2})\.(\d{2})\.\([^)]+\)\s*(\d{2}:\d{2})",
        text,
    )
    if not match:
        raise ValueError(f"Registration period not found: {text[:120]}")
    start_month, start_day, start_time, end_month, end_day, end_time = match.groups()
    return iso(start_month, start_day), iso(end_month, end_day), f"{start_time}~{end_time}"


def theater_rows() -> list[dict]:
    soup = BeautifulSoup(STAGE_HTML.read_text(encoding="utf-8"), "html.parser")
    tables = [table for table in soup.find_all("table") if "28회" in table.get_text(" ", strip=True)]
    if len(tables) != 2:
        raise ValueError(f"Expected one written and one practical official table; got {len(tables)}")

    written = [[cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"])]
               for row in tables[0].find_all("tr")][1:]
    if len(written) != 1 or len(written[0]) != 6 or written[0][0] != "28회":
        raise ValueError("Unexpected written exam table")
    written = written[0]
    if set(written[1].split()) != {"무대기계", "무대조명", "무대음향"}:
        raise ValueError("Written exam field list changed")
    start, end, times = registration(written[3])
    exam_match = re.search(r"(\d{2})\.(\d{2})", written[2])
    result_match = re.search(r"2026년\s*(\d{2})\.(\d{2})", written[5])
    if not exam_match or not result_match:
        raise ValueError("Written exam or result date missing")
    exam_date = iso(*exam_match.groups())
    result_date = iso(*result_match.groups())
    if (start, end, exam_date, result_date) != EXPECTED_STAGE_DATES["written"]:
        raise ValueError("Written 2026 official dates changed")
    rows = [{
        "field": "무대기계, 무대조명, 무대음향", "grade": None,
        "phase": "written", "phase_raw": "필기", "registration_start": start,
        "registration_end": end, "registration_times": times,
        "exam_date": exam_date, "exam_raw": written[2],
        "result_date": result_date, "result_raw": written[5],
        "location": written[4],
    }]

    practical_trs = tables[1].find_all("tr")[1:]
    if len(practical_trs) != 3:
        raise ValueError("Expected three practical fields")
    practical_cells = [[cell.get_text(" ", strip=True)
                        for cell in tr.find_all(["td", "th"])] for tr in practical_trs]
    if [len(c) for c in practical_cells] != [6, 2, 2] or practical_cells[0][0] != "28회":
        raise ValueError("Practical exam table shape changed")
    first = practical_cells[0]
    p_start, p_end, p_times = registration(first[3])
    result_match = re.search(r"2026년\s*(\d{2})\.(\d{2})", first[5])
    if not result_match:
        raise ValueError("Practical result date missing")
    p_result = iso(*result_match.groups())
    if (p_start, p_end) != EXPECTED_STAGE_DATES["practical_registration"] \
            or p_result != EXPECTED_STAGE_DATES["practical_result"]:
        raise ValueError("Practical registration or result date changed")
    for cells in practical_cells:
        field, raw_dates = cells[1:3] if len(cells) == 6 else cells
        if field not in ("무대조명", "무대음향", "무대기계"):
            raise ValueError(f"Unexpected practical field: {field}")
        matches = re.findall(r"([123])급\s*:\s*(\d{2})\.(\d{2})", raw_dates)
        if len(matches) != 3:
            raise ValueError(f"Expected three grade dates for {field}")
        dates = {int(grade): iso(month, day) for grade, month, day in matches}
        if dates != EXPECTED_STAGE_DATES[field]:
            raise ValueError(f"Official practical grade dates changed: {field}")
        for grade, month, day in matches:
            rows.append({
                "field": field, "grade": int(grade), "phase": "practical",
                "phase_raw": f"실기 ({field} {grade}급)",
                "registration_start": p_start, "registration_end": p_end,
                "registration_times": p_times, "exam_date": iso(month, day),
                "exam_raw": raw_dates, "result_date": p_result,
                "result_raw": first[5], "location": first[4],
            })
    if len(rows) != 10 or len({row["exam_date"] for row in rows}) != 10:
        raise ValueError("Expected ten distinct theater exam dates")
    return rows


def published_acquisition_evidence() -> dict[str, int]:
    """Published holder and issuance counts, keeping their units separate."""
    with fitz.open(STAGE_HOLDER_PDF) as pdf:
        if len(pdf) < 838:
            raise ValueError("National Theater yearbook is missing PDF page 838")
        holders_text = re.sub(r"\s+", "", pdf[837].get_text())
    holder_marker = (
        "무대예술전문인자격증소지자는2018년기준으로"
        "무대기계분야1304명,무대조명분야1368명,"
        "무대음향분야1892명으로총4564명이되었다."
    )
    if holder_marker not in holders_text:
        raise ValueError("National Theater distinct holder statement changed")
    stats = BeautifulSoup(STAGE_STATS_HTML.read_text(encoding="utf-8"), "html.parser")
    yearly = re.findall(r"['’](\d{2})년\s*:?\s*(\d+)명", stats.get_text(" ", strip=True))
    expected = [299, 282, 249, 242, 309, 433, 332, 343, 253, 333, 371, 408]
    if yearly != [(str(year), str(count)) for year, count in zip(range(14, 26), expected)]:
        raise ValueError("Government stage professional acquisition series changed")
    result_page = BeautifulSoup(CUSTOMS_RESULT_HTML.read_text(encoding="utf-8"), "html.parser")
    result_text = re.sub(r"\s+", "", result_page.get_text(" ", strip=True))
    if "2025년보세사자격취득자1,073명" not in result_text:
        raise ValueError("Customs 2025 acquisition count changed")
    return {"stage_2018_sound_holders": 1892,
            "stage_2018_field_total_holders": 4564,
            "stage_2014_2025_certificates_issued": sum(expected),
            "bonded_2025_credential_acquirers": 1073}


def customs_row() -> dict:
    notice_page = BeautifulSoup(CUSTOMS_NOTICE_HTML.read_text(encoding="utf-8"), "html.parser")
    if "2026년도 보세사 자격시험 시행계획 공고" not in notice_page.get_text(" ", strip=True):
        raise ValueError("Customs announcement identity changed")
    extracted = subprocess.check_output(["hwp5txt", str(CUSTOMS_HWP)], stderr=subprocess.DEVNULL).decode("utf-8")
    registration_match = re.search(
        r"\(정기\)\s*접수 기간\s*:\s*2026\.(\d+)\.(\d+)\.\([^)]+\)\s*"
        r"(\d{2}:\d{2})\s*~\s*(\d+)\.(\d+)\.\([^)]+\)\s*(\d{2}:\d{2})",
        extracted,
    )
    exam_match = re.search(r"시험 일시\s*:\s*2026\.(\d+)\.(\d+)\.\([^)]+\),\s*(\d{2}:\d{2})", extracted)
    result_match = re.search(r"합격자 발표일\(2026\.(\d+)\.(\d+)\.\)", extracted)
    if not registration_match or not exam_match or not result_match:
        raise ValueError("Customs HWP missing a required application/exam/result date")
    r_month, r_day, r_time, end_month, end_day, end_time = registration_match.groups()
    e_month, e_day, e_time = exam_match.groups()
    dates = (iso(r_month, r_day), iso(end_month, end_day),
             iso(e_month, e_day), iso(*result_match.groups()))
    if dates != EXPECTED_CUSTOMS_DATES:
        raise ValueError(f"Customs official 2026 dates changed: {dates}")
    if "2026.6.22.(월) 10:00 ~ 6.23.(화) 18:00" not in extracted:
        raise ValueError("Customs extra registration period changed")
    result_page = BeautifulSoup(CUSTOMS_RESULT_HTML.read_text(encoding="utf-8"), "html.parser")
    result_text = re.sub(r"\s+", "", result_page.get_text(" ", strip=True))
    if "8월12일(수)" not in result_text or "7월4일(토)" not in result_text or "560명" not in result_text:
        raise ValueError("Actual Customs result release does not corroborate the plan")
    return {
        "registration_start": dates[0], "registration_end": dates[1],
        "registration_times": f"{r_time}~{end_time}",
        "extra_registration": ("2026-06-22", "2026-06-23"),
        "exam_date": dates[2], "exam_time": e_time,
        "result_date": dates[3], "location": "서울, 부산 (시험장 개별 배정)",
    }


def build_events(stage: list[dict], customs: dict) -> list[dict]:
    events = []
    for index, item in enumerate(stage, 1):
        field = item["field"]
        grade = item["grade"]
        stage_id = f"{item['phase']}:{field}:{grade or 'all'}"
        event = empty_event(f"{STAGE_SOURCE}:{stage_id}", STAGE_SOURCE, index,
                            "무대예술전문인", item)
        exam_detail = "필기" if grade is None else f"실기 ({field} {grade}급)"
        event.update(
            source_record_id=f"28:{stage_id}", source_record_url=STAGE_URL,
            qualification_id="NP:무대예술전문인", qualification_type="국가전문자격",
            exam_title=f"2026년 제28회 무대예술전문인 {exam_detail}",
            exam_kind="무대예술전문인 자격검정", round_label="제28회",
            phase=item["phase"], phase_raw=item["phase_raw"],
            schedule_year="2026", schedule_year_basis="official_issuer_schedule",
            registration_start=item["registration_start"],
            registration_end=item["registration_end"],
            online_registration_raw=f"{item['registration_start']} {item['registration_times'].split('~')[0]} ~ {item['registration_end']} {item['registration_times'].split('~')[1]}",
            online_registration_start=item["registration_start"],
            online_registration_end=item["registration_end"],
            exam_date_raw=item["exam_raw"], exam_start=item["exam_date"],
            exam_end=item["exam_date"], exam_location=item["location"],
            result_date=item["result_date"],
        )
        events.append(event)
    event = empty_event(f"{CUSTOMS_SOURCE}:2026", CUSTOMS_SOURCE, 1, "보세사", customs)
    event.update(
        source_record_id="KCS-2026-70", source_record_url=CUSTOMS_URL,
        qualification_id="NP:보세사", qualification_type="국가전문자격",
        exam_title="2026년도 보세사 자격시험", exam_kind="보세사 자격시험",
        round_label="2026년도", phase="unspecified", phase_raw="자격시험",
        schedule_year="2026", schedule_year_basis="official_announcement",
        registration_start=customs["registration_start"],
        registration_end=customs["registration_end"],
        online_registration_raw="2026-04-06 10:00 ~ 2026-04-17 18:00 (정기접수); 2026-06-22 10:00 ~ 2026-06-23 18:00 (빈자리 추가 접수)",
        online_registration_start=customs["registration_start"],
        online_registration_end=customs["registration_end"],
        exam_date_raw="2026.7.4.(토)", exam_start=customs["exam_date"],
        exam_end=customs["exam_date"], exam_start_time=customs["exam_time"],
        exam_location=customs["location"], result_date=customs["result_date"],
    )
    events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    connection.execute("PRAGMA foreign_keys=ON")
    for qualification_id, name, issuer in (
        ("NP:무대예술전문인", "무대예술전문인", "국립중앙극장"),
        ("NP:보세사", "보세사", "한국관세물류협회"),
    ):
        identity = connection.execute(
            "SELECT family,name,managing_body FROM qualification WHERE id=?", (qualification_id,)
        ).fetchone()
        if identity != ("national_professional", name, issuer):
            raise ValueError(f"Qualification identity changed: {qualification_id}: {identity}")
    sources = {STAGE_SOURCE, CUSTOMS_SOURCE}
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? AND source_id NOT IN (?,?)",
            (event["qualification_id"], event["exam_start"], STAGE_SOURCE, CUSTOMS_SOURCE),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Another source already records {event['exam_start']}: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?,?)", tuple(sources)
    ).fetchone()[0]
    source_rows = (
        (STAGE_SOURCE, "제28회 무대예술전문인 자격검정 시험일정", "국립중앙극장", STAGE_URL, STAGE_HTML, 10),
        (CUSTOMS_SOURCE, "2026년도 보세사 자격시험 시행계획 공고", "관세청", CUSTOMS_URL, CUSTOMS_HWP, 1),
    )
    with connection:
        for source_id, title, provider, url, snapshot, count in source_rows:
            upsert_source(connection, {
                "id": source_id, "title": title, "provider": provider,
                "source_url": url, "raw_path": str(snapshot.relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.fromtimestamp(snapshot.stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": "2026-04-01" if source_id == CUSTOMS_SOURCE else None,
                "sha256": EXPECTED_SHA256[snapshot], "rows": count,
            })
        connection.execute("DELETE FROM exam_event WHERE source_id IN (?,?)", tuple(sources))
        connection.executemany(INSERT_EVENT, events)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign key errors: {violations[:3]}")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + len(events):
            raise ValueError("Unexpected exam event count change")
    return {"before": before, "after": after, "replaced": replaced,
            "inserted": len(events), "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    verify_snapshots()
    stage, customs = theater_rows(), customs_row()
    acquired = published_acquisition_evidence()
    events = build_events(stage, customs)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_events(connection, events)
    audit = {
        "as_of_kst": "2026-12-06", "sources": [
            {"url": STAGE_URL, "snapshot": str(STAGE_HTML.relative_to(ROOT)).replace("\\", "/"),
             "sha256": EXPECTED_SHA256[STAGE_HTML], "qualification_id": "NP:무대예술전문인"},
            {"url": CUSTOMS_URL, "attachment_url": CUSTOMS_ATTACHMENT_URL,
             "snapshot": str(CUSTOMS_HWP.relative_to(ROOT)).replace("\\", "/"),
             "sha256": EXPECTED_SHA256[CUSTOMS_HWP], "qualification_id": "NP:보세사"},
            {"url": CUSTOMS_URL, "snapshot": str(CUSTOMS_NOTICE_HTML.relative_to(ROOT)).replace("\\", "/"),
             "sha256": EXPECTED_SHA256[CUSTOMS_NOTICE_HTML]},
            {"url": CUSTOMS_RESULT_URL, "snapshot": str(CUSTOMS_RESULT_HTML.relative_to(ROOT)).replace("\\", "/"),
             "sha256": EXPECTED_SHA256[CUSTOMS_RESULT_HTML]},
            {"url": STAGE_STATS_URL, "snapshot": str(STAGE_STATS_HTML.relative_to(ROOT)).replace("\\", "/"),
             "sha256": EXPECTED_SHA256[STAGE_STATS_HTML]},
            {"url": STAGE_HOLDER_URL, "snapshot": str(STAGE_HOLDER_PDF.relative_to(ROOT)).replace("\\", "/"),
             "sha256": EXPECTED_SHA256[STAGE_HOLDER_PDF], "pdf_page_one_based": 838},
        ],
        "note": "These are completed 2026 cycles; no future exam date is inferred.",
        "published_acquisition_evidence": acquired,
        "acquired_count_basis": "The National Theater yearbook states 1,892 stage-sound certificate holders in 2018, establishing at least 1,892 unique holders for this credential even if fields overlap. Its stated 4,564 total across fields is not used as a unique-person count. The government indicator's 3,854 issuances are kept separate. Customs says 1,073 people acquired the bonded officer credential in 2025 alone.",
        "cumulative_1000_person_threshold_verified": {
            "NP:무대예술전문인": True, "NP:보세사": True,
        },
        "event_count": len(events),
        "by_qualification": {"NP:무대예술전문인": len(stage), "NP:보세사": 1},
        "event_dates": [{"qualification_id": e["qualification_id"], "title": e["exam_title"],
                         "registration_start": e["registration_start"],
                         "registration_end": e["registration_end"],
                         "exam_start": e["exam_start"], "result_date": e["result_date"]}
                        for e in events],
        "imported": args.do_import, "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"validated": True, "events": len(events), "imported": args.do_import,
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
