"""Local qualification search service. Binds only to 127.0.0.1.

Run from any directory: python web/server.py
Open http://127.0.0.1:8765/
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from contextlib import closing
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from live_schedule import LIVE_SCHEDULES, LookupResult, SOURCE_URL as LIVE_SOURCE_URL, years_to_check
from search_index import displayed_grade, former_names, name_matches, search_matches, visible_qualification_sql


ROOT = Path(__file__).resolve().parent.parent
PUBLIC = Path(__file__).resolve().parent / "public"
DATABASE = ROOT / "catalog.sqlite3"
LAW_FIELDS = json.loads((ROOT / "law_fields_2026.json").read_text(encoding="utf-8"))["by_name"]
INSTITUTION_FILES = (
    "moel_2026_institutions.json",
    "qnet_verified_institutions.json",
    "verified_institutions.json",
)


def load_verified_institutions() -> dict[str, dict]:
    result: dict[str, dict] = {}
    for filename in INSTITUTION_FILES:
        path = ROOT / filename
        if not path.exists():
            continue
        for identifier, evidence in json.loads(path.read_text(encoding="utf-8"))["by_id"].items():
            previous = result.get(identifier)
            if previous and previous["institution"] != evidence["institution"]:
                raise ValueError(f"Conflicting official institution for {identifier}")
            result[identifier] = evidence
    return result


VERIFIED_INSTITUTIONS = load_verified_institutions()
SCHEDULE_SOURCES_FILE = ROOT / "non_qnet_schedule_sources.json"
PRIVATE_SOURCE_FILES = (
    SCHEDULE_SOURCES_FILE,
    ROOT / "private_six_schedule_sources_20261125.json",
    ROOT / "private_next_schedule_sources_20261125.json",
    ROOT / "private_batch_b_schedule_sources_20261125.json",
    ROOT / "private_batch_c_schedule_sources_20261125.json",
    ROOT / "private_batch_d_schedule_sources_20261125.json",
    ROOT / "private_batch_e_schedule_sources_20261125.json",
)
SCHEDULE_SOURCES = (
    json.loads(SCHEDULE_SOURCES_FILE.read_text(encoding="utf-8")).get("by_institution", {})
    if SCHEDULE_SOURCES_FILE.exists() else {}
)
QUALIFICATION_SOURCE_FILES = (
    SCHEDULE_SOURCES_FILE,
    ROOT / "qnet_professional_display_notes_20261125.json",
    ROOT / "non_qnet_schedule_sources_firsthalf_20261125.json",
    ROOT / "national_secondhalf_display_notes_20261125.json",
    ROOT / "private_seven_display_notes_20261125.json",
    ROOT / "private_high_annual_schedule_sources_20261128.json",
    ROOT / "private_fda_schedule_note_20261204.json",
    ROOT / "private_kait_ai_common_schedule_note_20261206_agent.json",
    ROOT / "national_six_display_notes_20261206_agent.json",
    ROOT / "private_icqa_video_2027_note_20261206.json",
    *PRIVATE_SOURCE_FILES[1:],
)


def load_qualification_schedule_sources() -> dict[str, dict]:
    result: dict[str, dict] = {}
    for path in QUALIFICATION_SOURCE_FILES:
        if not path.exists():
            continue
        for identifier, source in json.loads(path.read_text(encoding="utf-8")).get("by_qualification", {}).items():
            previous = result.get(identifier)
            if previous and previous != source:
                raise ValueError(f"Conflicting official schedule source for {identifier}: {path.name}")
            result[identifier] = source
    return result


QUALIFICATION_SCHEDULE_SOURCES = load_qualification_schedule_sources()


def load_private_schedule_sources(section: str) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for path in PRIVATE_SOURCE_FILES:
        if not path.exists():
            continue
        for key, source in json.loads(path.read_text(encoding="utf-8")).get(section, {}).items():
            previous = result.get(key)
            if previous and previous != source:
                raise ValueError(f"Conflicting official private schedule source for {key}: {path.name}")
            result[key] = source
    return result


PRIVATE_SCHEDULE_SOURCES = load_private_schedule_sources("by_private_issuer")
PRIVATE_SCHEDULE_SOURCES_BY_WEBSITE = load_private_schedule_sources("by_private_website")
PQI_DETAIL_LINKS = json.loads((ROOT / "pqi_detail_links.json").read_text(encoding="utf-8"))
PQI_DETAIL_IDS = PQI_DETAIL_LINKS["by_qualification"]
PQI_DETAIL_URL_TEMPLATE = PQI_DETAIL_LINKS["url_template"]
KST = timezone(timedelta(hours=9))
FAMILIES = {"private", "national_technical", "national_professional", "public_certification",
            "registration_open"}

# Keep representative, fully sourced records visible before the date-sorted catalog.
# IDs are used instead of names so a renamed qualification does not move silently.
FEATURED_QUALIFICATION_IDS = (
    "NT:기능사:프로그래밍기능사",
    "NT:기능사:웹디자인개발기능사",
    "LAW2026:377",  # 정보보안기사
    "LAW2026:389",  # 정보통신기사
    "NT:기능사:정보기기운용기능사",
    "NT:기능사:컴퓨터그래픽기능사",
    "LAW2026:366",  # 게임프로그래밍전문가
    "NT:기사:로봇소프트웨어개발기사",
    "NT:기사:전자기사",
    "NT:기술사:정보관리기술사",
    "NP:사회복지사",
    "NP:공인회계사",
    "NP:간호사",
    "NP:약사",
    "NP:변리사",
    "NP:유통관리사",
    "NP:공인노무사",
    "NP:동물보건사",
    "NP:세무사",
    "NP:소방시설관리사",
)
PHASES = {"written", "practical", "practical_or_oral", "unspecified"}
def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{DATABASE.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def date_today() -> str:
    return datetime.now(KST).date().isoformat()


def pqi_registration_url(item: dict) -> str | None:
    if item["family"] != "private":
        return None
    detail_id = PQI_DETAIL_IDS.get(item["id"])
    return PQI_DETAIL_URL_TEMPLATE.format(detail_id) if detail_id else None


def schedule_source_for(item: dict) -> dict:
    """Return a separately verified issuer schedule page, when available."""
    exact = QUALIFICATION_SCHEDULE_SOURCES.get(item["id"])
    if item["family"] == "private":
        website_host = (urlsplit(item.get("website") or "").hostname or "").removeprefix("www.")
        issuer = (PRIVATE_SCHEDULE_SOURCES_BY_WEBSITE.get(website_host)
                  or PRIVATE_SCHEDULE_SOURCES.get(item.get("managing_body"), {}))
        if exact and exact.get("kind") in {"pqi_registration", "registration_record"} and issuer:
            return {**issuer, "registration_url": exact.get("url")}
        return exact or issuer or {}
    if exact:
        return exact
    if item["family"] != "national_technical":
        return {}
    evidence = VERIFIED_INSTITUTIONS.get(item["id"])
    body = evidence["institution"] if evidence and evidence["name"] == item["name"] else item.get("managing_body")
    return SCHEDULE_SOURCES.get(body, {})


def qnet_identity(connection: sqlite3.Connection, item: dict) -> tuple[str, str] | None:
    if item["family"] not in {"national_technical", "national_professional"}:
        return None
    row = connection.execute(
        "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=? ORDER BY qnet_code LIMIT 1",
        (item["id"],),
    ).fetchone()
    if not row:
        return None
    kind = "T" if item["family"] == "national_technical" else "S"
    return str(row["qnet_code"]).zfill(4), kind


def numeric_grade(value: str | None) -> int | None:
    match = re.search(r"(?<!\d)(\d{1,2})\s*급(?!\d)", value or "")
    return int(match.group(1)) if match else None


def aice_requested_grade(identifier: str, query: str) -> str | None:
    """AICE shares one registration ID across four separately dated grades."""
    if identifier != "P:2022-004642":
        return None
    match = re.search(
        r"(?<![a-z])(?:aice\s*)?(basic|associate|professional|junior)(?![a-z])",
        query, re.IGNORECASE,
    )
    return match.group(1).casefold() if match else None


def event_grades(event: dict) -> set[int]:
    text = " ".join(str(event.get(field) or "")
                    for field in ("exam_title", "round_label"))
    grades = {int(value) for value in re.findall(r"(?<!\d)(\d{1,2})\s*급(?!\d)", text)}
    for start, end in re.findall(
        r"(?<!\d)(\d{1,2})\s*급\s*[~～\-–—∼]\s*(\d{1,2})\s*급(?!\d)", text
    ):
        low, high = sorted((int(start), int(end)))
        if high - low <= 20:
            grades.update(range(low, high + 1))
    return grades


def round_number(label: str | None) -> int | None:
    if not label:
        return None
    match = re.search(r"(?:제\s*)?(\d+)\s*회", label)
    if match:
        return int(match.group(1))
    return int(label) if label.isdigit() else None


def same_exam_sitting(saved: dict, live: dict) -> bool:
    """Supersede only a stored sitting represented by the live API."""
    if (not live.get("exam_start") or
            str(saved.get("schedule_year")) != str(live.get("schedule_year"))):
        return False
    if saved.get("source_id") == "qnet-2027-third-written-practical":
        # The API's broad practical window does not contain this component's time.
        return False
    stage = saved.get("phase_raw") or ""
    if saved.get("source_id") == "qnet-2027-professional-preannouncement":
        if "3차" in stage:
            return False  # the integrated API only exposes first/second stages
        expected = ({"written", "practical_or_oral"} if "1,2차" in stage
                    else {"written"} if "1차" in stage
                    else {"practical_or_oral"} if "2차" in stage else set())
        if expected and live.get("phase") not in expected:
            return False
    elif saved.get("phase") not in {live.get("phase"), "unspecified"}:
        if not (saved.get("phase") == "practical"
                and live.get("phase") == "practical_or_oral"):
            return False
    saved_start, live_start = saved.get("exam_start"), live.get("exam_start")
    saved_end = saved.get("exam_end") or saved_start
    live_end = live.get("exam_end") or live_start
    overlapping = bool(saved_start and saved_end and saved_start <= live_end
                       and live_start <= saved_end)
    stored_round = round_number(saved.get("round_label"))
    current_round = round_number(live.get("round_label"))
    return overlapping or bool(stored_round is not None and current_round is not None
                               and stored_round == current_round)


def next_saved_event(connection: sqlite3.Connection, identifier: str,
                     live_events: list[dict] | None = None,
                     requested_grade: int | None = None,
                     requested_aice_grade: str | None = None) -> dict | None:
    today = date_today()
    event_columns = {column[1] for column in connection.execute("PRAGMA table_info(exam_event)")}
    phase_raw_value = "e.phase_raw" if "phase_raw" in event_columns else "NULL"
    phase_raw_column = f"{phase_raw_value} AS phase_raw"
    basis_value = "e.schedule_year_basis" if "schedule_year_basis" in event_columns else "NULL"
    rows = [dict(row) for row in connection.execute(
        f"SELECT e.exam_start, e.exam_end, e.phase, {phase_raw_column}, e.exam_title, "
        f"e.round_label, e.schedule_year, {basis_value} AS schedule_year_basis, e.source_id, s.source_url "
        "FROM exam_event e JOIN source_dataset s ON s.id=e.source_id "
        "WHERE e.qualification_id=? AND e.exam_start IS NOT NULL "
        "AND COALESCE(e.exam_end, e.exam_start)>=? "
        "AND (e.exam_end IS NULL OR e.exam_end>=e.exam_start) "
        "AND (e.result_date IS NULL OR e.result_date>=e.exam_start) "
        f"ORDER BY CASE WHEN {basis_value}='official_preannouncement_window' "
        "OR (e.source_id='qnet-2027-professional-preannouncement' "
        f"AND {phase_raw_value}='종목별 분산 시행기간') THEN 1 ELSE 0 END, "
        "CASE WHEN e.exam_start>? THEN 0 ELSE 1 END, "
        "CASE WHEN e.exam_start>? THEN e.exam_start END ASC, "
        "CASE WHEN e.exam_start<=? THEN e.exam_start END DESC, "
        "COALESCE(e.exam_end, e.exam_start) ASC",
        (identifier, today, today, today, today),
    )]
    if live_events:
        rows = [row for row in rows
                if not any(same_exam_sitting(row, live) for live in live_events)]
    if requested_grade is not None:
        labelled = [(row, event_grades(row)) for row in rows]
        if any(grades for _, grades in labelled):
            rows = [row for row, grades in labelled if requested_grade in grades]
    if requested_aice_grade is not None:
        title = re.compile(rf"\bAICE\s+{re.escape(requested_aice_grade)}\b", re.IGNORECASE)
        rows = [row for row in rows if title.search(row.get("exam_title") or "")]
    return rows[0] if rows else None


def live_event_years(result: LookupResult | None) -> set[str]:
    """Only a year with an actual API exam date supersedes its saved plan."""
    if not result or result.status != "live":
        return set()
    requested = {str(year) for year in result.years}
    return {str(event["schedule_year"]) for event in result.events
            if event.get("exam_start") and str(event.get("schedule_year")) in requested}


CHECKED_NO_DATE_SOURCE_KINDS = frozenset({
    "official_notice", "official_exact_exam", "issuer_schedule_page",
    "issuer_calendar", "preliminary_window",
})
# An older notice or a current registration page does not establish that the
# next schedule is unpublished. These exact qualifications have a checked
# official notice or exam page explicitly covering the missing future date.
CONFIRMED_NO_DATE_QUALIFICATIONS = frozenset({
    "NP:연구실안전관리사",
    "NP:스마트농업관리사",
    "P:2021-004248",
    "P:2013-0972",
    "NT:기사:프레스금형기사",
    "NT:산업기사:궤도장비정비산업기사",
    "NT:산업기사:제품디자인산업기사",
    "NT:산업기사:광학기기산업기사",
    "QN:T:9537",
    "NT:기능사:궤도장비정비기능사",
    "NT:기능사:제품응용모델링기능사",
    "NT:기능사:신발제조기능사",
    "NT:산업기사:포장산업기사",
    "NT:기능사:석공예기능사",
    "LAW2026:49",
    "NP:응급구조사",
    "NP:치과기공사",
    "NP:소방안전교육사",
    "NP:호텔경영사",
    "NP:말조련사",
    "NP:재활승마지도사",
    "NP:장제사",
    "NP:간호조무사",
    "NP:건강운동관리사",
    "NP:건축물에너지평가사",
    "NP:무대예술전문인",
    "NP:치유농업사",
    "NP:목재교육전문가",
    "NP:보건의료정보관리사",
    "NP:상수도관망시설운영관리사",
    "NP:언어재활사",
    "NP:작업치료사",
    "NP:환경교육사",
    "NP:위생사",
    "NP:전문간호사",
    "NP:보세사",
    "NP:법무사",
    "NP:보험계리사",
    "NP:보험중개사",
    "NP:손해사정사",
    "NP:임상영양사",
    "NP:기록물관리전문요원",
    "NP:주택관리사",
    "P:2008-0506",
    "P:2008-0212",
    "P:2008-0213",
    "P:2021-002652",
    "P:2008-0118",
    "P:2008-0013",
    "P:2008-0280",
    "P:2020-001066",  # FDA issuer explicitly says next year's schedule will follow.
    "PUBLIC:ged-elementary",
    "PUBLIC:ged-middle",
    "PUBLIC:ged-high",  # Checked current education-office announcement lists on 2026-12-04.
})
NO_COMMON_EXAM_QUALIFICATIONS = frozenset({
    "NP:국외여행인솔자",
    "NP:데이터거래사",
    "NP:도시농업관리사",
    "NP:보육교사",
    "NP:사서",
    "NP:아이돌봄사",
    "NP:안마사",
    "NP:어린이집원장",
    "NP:의료사회복지사",
    "NP:장례지도사",
    "NP:정신건강간호사",
    "NP:정신건강사회복지사",
    "NP:정신건강임상심리사",
    "NP:정신건강작업치료사",
    "NP:종자관리사",
    "NP:철도운행안전관리자",
    "NP:평생교육사",
    "NP:학교사회복지사",
})


PERSONAL_EXAM_SOURCE_KINDS = frozenset({
    "on_demand_exam", "official_course_online_exam", "course_schedule",
    "issuer_course_exam_schedule", "academic_assessment",
})


def is_preliminary_window(event: dict | None) -> bool:
    return bool(event and (
        event.get("schedule_year_basis") == "official_preannouncement_window"
        or (event.get("source_id") == "qnet-2027-professional-preannouncement"
            and event.get("phase_raw") == "종목별 분산 시행기간")
    ))


def schedule_date_state(status: str, has_next_exam: bool,
                        exact_source: dict,
                        preliminary_window: bool = False,
                        qualification_id: str | None = None) -> str:
    """Distinguish an unverified date from a checked notice with no fixed date."""
    if has_next_exam and preliminary_window:
        return "preliminary_window"
    if has_next_exam:
        return "dated"
    if (qualification_id in NO_COMMON_EXAM_QUALIFICATIONS
            and exact_source.get("kind") == "no_common_exam"
            and exact_source.get("url") and exact_source.get("note")):
        return "no_common_exam"
    if (qualification_id in CONFIRMED_NO_DATE_QUALIFICATIONS
            and exact_source.get("url") and exact_source.get("note")
            and exact_source.get("kind") in CHECKED_NO_DATE_SOURCE_KINDS):
        return "checked_no_date"
    # An empty Q-Net API response only proves the API has no date. Another
    # official notice may still exist, so it cannot mean publication is absent.
    if status in {"empty", "partial"}:
        return "unverified"
    if status not in {"unsupported", "unavailable"}:
        return "unverified"
    if not (exact_source.get("url") and exact_source.get("note")):
        return "unverified"
    kind = exact_source.get("kind")
    if kind == "rolling_exam":
        return "rolling"
    if kind in PERSONAL_EXAM_SOURCE_KINDS:
        return "individual"
    # A PQI registration page or an issuer homepage is not a checked exam notice.
    return "unverified"


def apply_schedule_lookup(connection: sqlite3.Connection, item: dict,
                          identity: tuple[str, str] | None,
                          result: LookupResult | None,
                          requested_grade: int | None = None,
                          requested_aice_grade: str | None = None) -> None:
    """Use official live dates only when a complete API response was validated."""
    today = date_today()
    live_events = list(result.events) if result and result.status == "live" else []
    live_years = live_event_years(result)
    saved = next_saved_event(connection, item["id"], live_events,
                            requested_grade, requested_aice_grade)
    future_live = [event for event in live_events
                   if event["exam_start"] and (event["exam_end"] or event["exam_start"]) >= today]
    candidates = [(event, "live") for event in future_live]
    if saved:
        candidates.append((saved, "stored"))
    # Prefer the next future exam; show an ongoing period if none is upcoming.
    candidates.sort(key=lambda pair: (is_preliminary_window(pair[0]),
                                      pair[0]["exam_start"] <= today,
                                      pair[0]["exam_start"]))
    chosen, origin = candidates[0] if candidates else (None, None)
    item["next_exam_start"] = chosen["exam_start"] if chosen else None
    item["next_exam_end"] = chosen["exam_end"] if chosen else None
    item["next_exam_phase"] = chosen["phase"] if chosen else None
    item["next_exam_title"] = chosen.get("exam_title") if chosen else None
    item["next_exam_is_preliminary_window"] = is_preliminary_window(chosen)
    item["next_exam_requested_grade"] = requested_grade
    item["next_exam_status"] = (
        "upcoming" if chosen and chosen["exam_start"] > today
        else "ongoing" if chosen else None
    )
    has_stored = bool(item.get("has_schedule"))
    if "has_schedule" not in item:
        has_stored = bool(connection.execute(
            "SELECT 1 FROM exam_event WHERE qualification_id=? LIMIT 1", (item["id"],)
        ).fetchone())
    item["has_schedule"] = has_stored or bool(live_events)
    if origin == "live":
        status, reason = "live", None
    elif origin == "stored":
        if result and result.status == "live":
            requested_years = {str(year) for year in result.years}
            reason = (
                "이 회차 또는 시험 단계는 Q-Net API에 없어 공식 공고 일정을 표시합니다."
                if saved and saved["schedule_year"] in live_years else
                "공식 공고 일정입니다. Q-Net API에는 해당 연도 시험 날짜가 아직 없습니다."
                if saved and saved["schedule_year"] in requested_years else
                "공식 공고 일정입니다. Q-Net API 조회 범위 밖의 연도입니다."
            )
        elif result and result.status == "unavailable":
            reason = f"{result.reason or '공식 API 조회에 실패했습니다.'} 공식 공고 일정을 표시합니다."
        elif result and result.status == "unconfigured":
            reason = "공식 API 인증키가 없어 저장된 공식 공고 일정을 표시합니다."
        else:
            reason = "공식 공고에서 저장한 일정입니다."
        if item["next_exam_is_preliminary_window"]:
            reason = (
                "공식 사전공고의 시험 기간입니다. 이 종목의 정확한 시험일과 시험장은 "
                "아직 공개되지 않았으므로 최종 시행계획을 확인해 주세요."
            )
        status = "stored"
    elif result and result.status == "live":
        if any(event.get("exam_start") is None for event in live_events):
            status, reason = "partial", "공식 API에 원서접수 등 일부 정보가 있지만 시험 날짜는 아직 확인되지 않았습니다."
        else:
            status, reason = "empty", "공식 API에서 다음 시험일이 확인되지 않았습니다."
    elif identity:
        status, reason = "unavailable", (
            result.reason if result else
            "공식 API 인증키가 설정되지 않았습니다." if not LIVE_SCHEDULES.key
            else "상세 화면에서 공식 API를 확인할 수 있습니다."
        )
    else:
        status = "unsupported"
        reason = (
            "민간자격 등록정보에는 시험 날짜가 없습니다. 자격관리기관의 공식 공고에서 확인해야 합니다."
            if item["family"] == "private" else
            "이 자격의 향후 시험 날짜는 아직 연결되지 않았습니다. 시행기관의 공식 일정을 확인해야 합니다."
        )
    qualification_source = QUALIFICATION_SCHEDULE_SOURCES.get(item["id"], {})
    source = schedule_source_for(item) if not identity else {}
    if status == "stored":
        stored_source_url = saved["source_url"] if saved else None
        if not stored_source_url:
            stored_source = connection.execute(
                "SELECT s.source_url FROM exam_event e JOIN source_dataset s ON s.id=e.source_id "
                "WHERE e.qualification_id=? ORDER BY e.exam_start DESC LIMIT 1",
                (item["id"],),
            ).fetchone()
            stored_source_url = stored_source["source_url"] if stored_source else None
        if stored_source_url:
            source = {"url": stored_source_url, "label": "공식 출처", "kind": "schedule"}
    elif identity:
        source = (qualification_source if status in {"empty", "partial", "unavailable"} and qualification_source
                  else {"url": LIVE_SOURCE_URL, "label": "공식 출처", "kind": "schedule"})
    if status in {"empty", "partial", "unsupported", "unavailable"} and qualification_source.get("note"):
        reason = qualification_source["note"]
    if status == "unsupported" and source.get("note"):
        reason = source["note"]
    if status == "unsupported" and requested_grade is not None and has_stored:
        reason = f"{requested_grade}급의 다음 시험 날짜는 아직 확인되지 않았습니다. 상세 일정의 등급을 확인해 주세요."
    item["schedule_lookup"] = {
        "status": status,
        "date_state": schedule_date_state(
            status, bool(chosen), qualification_source,
            item["next_exam_is_preliminary_window"], item["id"],
        ),
        "checked_at_kst": result.checked_at_kst if result else None,
        "source_url": source.get("url"),
        "source_label": source.get("label"),
        "source_kind": source.get("kind"),
        "status_label": source.get("status_label"),
        "calendar_checked_period": source.get("calendar_checked_period"),
        "related_qualification_id": qualification_source.get("related_qualification_id"),
        "related_qualification_label": qualification_source.get("related_qualification_label"),
        "registration_url": source.get("registration_url") or pqi_registration_url(item),
        "reason": reason,
    }


def param(query: dict[str, list[str]], name: str, default: str = "") -> str:
    return query.get(name, [default])[0].strip()


def integer_param(query: dict[str, list[str]], name: str, default: int, maximum: int) -> int:
    value = param(query, name, str(default))
    try:
        number = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if number < 1:
        raise ValueError(f"{name} must be positive")
    return min(number, maximum)


def stats(connection: sqlite3.Connection) -> dict:
    event_columns = {row[1] for row in connection.execute("PRAGMA table_info(exam_event)")}
    basis_value = "COALESCE(schedule_year_basis,'')" if "schedule_year_basis" in event_columns else "''"
    by_family = {row["family"]: row["n"] for row in connection.execute(
        f"SELECT q.family, COUNT(*) AS n FROM qualification q "
        f"WHERE {visible_qualification_sql(connection)} GROUP BY q.family"
    )}
    return {
        "total_qualifications": sum(by_family.values()),
        "by_family": by_family,
        "active_private": connection.execute(
            f"SELECT COUNT(*) FROM qualification q WHERE q.family='private' "
            f"AND {visible_qualification_sql(connection)}"
        ).fetchone()[0],
        "total_exam_events": connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0],
        "qnet_scheduled_codes_2026": connection.execute(
            "SELECT COUNT(DISTINCT qualification_code) FROM exam_event "
            "WHERE source_id='qnet-legacy-2026' AND schedule_year='2026'"
        ).fetchone()[0],
        "structured_events_2027": connection.execute(
            "SELECT COUNT(*) FROM exam_event "
            "WHERE exam_start>='2027-01-01' AND exam_start<'2028-01-01'"
        ).fetchone()[0],
        "exact_events_2027": connection.execute(
            "SELECT COUNT(*) FROM exam_event "
            "WHERE exam_start>='2027-01-01' AND exam_start<'2028-01-01' "
            f"AND {basis_value}!='official_preannouncement_window'"
        ).fetchone()[0],
        "preliminary_windows_2027": connection.execute(
            "SELECT COUNT(*) FROM exam_event "
            "WHERE exam_start>='2027-01-01' AND exam_start<'2028-01-01' "
            f"AND {basis_value}='official_preannouncement_window'"
        ).fetchone()[0],
        "last_updated": connection.execute(
            "SELECT MAX(retrieved_at_kst) FROM source_dataset"
        ).fetchone()[0],
    }


def enrich_qualification_items(connection: sqlite3.Connection, items: list[dict],
                               fetch_live_search: bool = False,
                               fresh_single: bool = False,
                               search_query: str = "") -> list[dict]:
    """Add a verified field and the next usable exam period to search cards."""
    identities: list[tuple[str, str] | None] = []
    has_overview_evidence = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='qualification_overview_evidence'"
    ).fetchone() is not None
    for item in items:
        item["grade"] = displayed_grade(item["id"], item.get("grade"))
        item["pqi_registration_url"] = pqi_registration_url(item)
        institution_evidence = VERIFIED_INSTITUTIONS.get(item["id"])
        if institution_evidence and institution_evidence["name"] == item["name"]:
            item["managing_body"] = institution_evidence["institution"]
        qnet = connection.execute(
            "SELECT qnet_code, raw_payload_json FROM qnet_catalog_map "
            "WHERE qualification_id=? ORDER BY qnet_code LIMIT 1",
            (item["id"],),
        ).fetchone()
        payload = json.loads(qnet["raw_payload_json"]) if qnet else {}
        law_record = LAW_FIELDS.get(item["name"], {}) if item["family"] == "national_technical" else {}
        category = item.get("grade") or law_record.get("grade") or payload.get("seriesnm")
        item["qualification_category"] = (
            None if category in {"없음", "등급없음", "해당없음"} else category
        )
        field_parts = list(dict.fromkeys(filter(None, (
            payload.get("obligfldnm"), payload.get("mdobligfldnm")
        ))))
        law_field = law_record.get("field_name")
        if law_field and " > " in law_field:
            major, middle = law_field.split(" > ", 1)
            if major == middle:
                law_field = major
        item["field_name"] = (
            law_field if item["family"] == "national_technical" else None
        ) or " > ".join(field_parts) or None
        if not item["field_name"] and has_overview_evidence:
            display = connection.execute(
                "SELECT display_group FROM qualification_overview_evidence "
                "WHERE qualification_id=?", (item["id"],)
            ).fetchone()
            item["field_name"] = display[0] if display else None

        identity = (str(qnet["qnet_code"]).zfill(4),
                    "T" if item["family"] == "national_technical" else "S") if qnet else None
        identities.append(identity)
        item["qnet_live_lookup_available"] = bool(identity and LIVE_SCHEDULES.key)
        item["qnet_live_lookup_attempted"] = bool(identity and fetch_live_search and LIVE_SCHEDULES.key)

    live_results: dict[tuple[str, str], LookupResult] = {}
    targets = list(dict.fromkeys(identity for identity in identities if identity))
    if fetch_live_search and LIVE_SCHEDULES.key and targets:
        years = years_to_check()
        if fresh_single and len(targets) == 1:
            live_results[targets[0]] = LIVE_SCHEDULES.lookup(*targets[0], years)
        else:
            # Search only the visible page. The client deduplicates repeat queries.
            with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
                results = pool.map(lambda identity: LIVE_SCHEDULES.lookup_search(*identity, years), targets)
                live_results = dict(zip(targets, results))
    for item, identity in zip(items, identities):
        result = live_results.get(identity) if identity else None
        grade = (numeric_grade(search_query)
                 if item["family"] in {"private", "national_professional"} else None)
        apply_schedule_lookup(connection, item, identity, result, grade,
                              aice_requested_grade(item["id"], search_query))
    return items


def open_registration_qualifications(connection: sqlite3.Connection, search: str,
                                     page: int, limit: int) -> dict:
    """Browse stored official exam sittings whose application window includes today.

    One qualification can have several open grades or rounds. The card shows
    the most recently opened sitting whose deadline has not arrived today,
    when available. Today-deadline sittings follow all others. Its detail
    still shows all stored sittings. Dates use Korea Standard Time.
    """
    today = date_today()
    website_column = (
        "q.website" if any(row[1] == "website" for row in connection.execute(
            "PRAGMA table_info(qualification)")) else "NULL AS website"
    )
    rows = connection.execute(f"""
        WITH open_sittings AS (
            SELECT e.qualification_id, e.registration_start, e.registration_end,
                   e.exam_start, e.exam_end, e.phase,
                   COALESCE(NULLIF(e.source_record_url, ''), event_source.source_url)
                       AS registration_source_url,
                   ROW_NUMBER() OVER (
                       PARTITION BY e.qualification_id
                       ORDER BY CASE WHEN e.registration_end=? THEN 1 ELSE 0 END,
                                e.registration_start DESC, e.registration_end,
                                e.exam_start, e.id
                   ) AS sitting_rank
            FROM exam_event e
            JOIN source_dataset event_source ON event_source.id=e.source_id
            WHERE e.qualification_id IS NOT NULL
              -- These sittings are tied to particular schools or academies;
              -- a listed date does not establish general public registration.
              AND e.source_id<>'topas-online-test-live-20261206'
              AND e.source_id<>'ncook-cafe-barista-dec2026-private-high-agent'
              AND e.source_id<>'kbia-cafe-2026-p1'
              AND e.source_id NOT LIKE 'cbaw-coffee-future-20261206-%'
              AND COALESCE(e.exam_title, '') NOT LIKE '%접수%예정%'
              AND COALESCE(e.exam_title, '') NOT LIKE '%응시 가능 여부 확인%'
              AND COALESCE(e.exam_title, '') NOT LIKE '%해당 기관%'
              AND COALESCE(e.exam_title, '') NOT LIKE '%해당기관%'
              AND COALESCE(e.exam_title, '') NOT LIKE '%소속자만%'
              AND e.registration_start<=? AND e.registration_end>=?
              AND e.registration_start<=e.registration_end
              AND e.exam_start IS NOT NULL
              AND COALESCE(e.exam_end, e.exam_start)>=?
              AND (e.exam_end IS NULL OR e.exam_end>=e.exam_start)
              AND (e.result_date IS NULL OR e.result_date>=e.exam_start)
              AND COALESCE(e.schedule_year_basis, '')<>'official_preannouncement_window'
              AND NOT (e.source_id='qnet-2027-professional-preannouncement'
                       AND e.phase_raw='종목별 분산 시행기간')
        )
        SELECT q.id, q.name, q.family, q.grade, q.managing_body, q.ministry,
               q.status, {website_column}, q.registered_on, s.source_url,
               1 AS has_schedule,
               o.registration_start AS open_registration_start,
               o.registration_end AS open_registration_end,
               o.exam_start AS open_exam_start,
               o.exam_end AS open_exam_end,
               o.phase AS open_phase,
               o.registration_source_url AS open_source_url
        FROM open_sittings o
        JOIN qualification q ON q.id=o.qualification_id
        JOIN source_dataset s ON s.id=q.source_id
        WHERE o.sitting_rank=1 AND {visible_qualification_sql(connection)}
        ORDER BY CASE WHEN o.registration_end=? THEN 1 ELSE 0 END,
                 o.registration_start DESC, o.registration_end,
                 o.exam_start, q.name COLLATE NOCASE, q.id
    """, (today, today, today, today, today)).fetchall()
    matches = {match["id"]: match for match in search_matches(connection, search)
               } if search else {}
    if search:
        rows = [row for row in rows if row["id"] in matches]
    total = len(rows)
    selected = rows[(page - 1) * limit:page * limit]
    items = []
    for row in selected:
        item = dict(row)
        item["open_registration"] = {
            "registration_start": item.pop("open_registration_start"),
            "registration_end": item.pop("open_registration_end"),
            "exam_start": item.pop("open_exam_start"),
            "exam_end": item.pop("open_exam_end"),
            "phase": item.pop("open_phase"),
            "source_url": item.pop("open_source_url"),
        }
        item["has_schedule"] = True
        if search:
            item["matched_alias"] = matches[item["id"]]["matched_alias"]
            item["matched_alias_kind"] = matches[item["id"]]["matched_alias_kind"]
        items.append(item)
    return {"items": enrich_qualification_items(connection, items),
            "total": total, "page": page, "limit": limit, "as_of_date": today}


def qualifications(connection: sqlite3.Connection, query: dict[str, list[str]]) -> dict:
    family = param(query, "family", "all") or "all"
    if family != "all" and family not in FAMILIES:
        raise ValueError("Unknown qualification family")
    search = param(query, "q")[:120]
    page = integer_param(query, "page", 1, 100_000)
    limit = integer_param(query, "limit", 20, 50)
    if family == "registration_open":
        return open_registration_qualifications(connection, search, page, limit)
    website_column = (
        "q.website" if any(row[1] == "website" for row in connection.execute(
            "PRAGMA table_info(qualification)")) else "NULL AS website"
    )
    if search:
        matches = search_matches(connection, search, family)
        total = len(matches)
        selected = matches[(page - 1) * limit:page * limit]
        if not selected:
            return {"items": [], "total": total, "page": page, "limit": limit}
        identifiers = [match["id"] for match in selected]
        placeholders = ",".join("?" for _ in identifiers)
        sql = f"""
            SELECT q.id, q.name, q.family, q.grade, q.managing_body, q.ministry, q.status, {website_column},
                   q.registered_on, s.source_url,
                   EXISTS(SELECT 1 FROM exam_event e WHERE e.qualification_id=q.id) AS has_schedule
            FROM qualification q JOIN source_dataset s ON s.id=q.source_id
            WHERE q.id IN ({placeholders}) AND {visible_qualification_sql(connection)}
        """
        by_id = {row["id"]: row for row in connection.execute(sql, identifiers)}
        items = [
            {**dict(by_id[match["id"]]), "has_schedule": bool(by_id[match["id"]]["has_schedule"]),
             "matched_alias": match["matched_alias"],
             "matched_alias_kind": match["matched_alias_kind"]}
            for match in selected if match["id"] in by_id
        ]
        return {"items": enrich_qualification_items(connection, items,
                                                     fetch_live_search=True, fresh_single=total == 1,
                                                     search_query=search),
                "total": total, "page": page, "limit": limit}
    where = [visible_qualification_sql(connection)]
    values: list[object] = []
    if family != "all":
        where.append("q.family = ?")
        values.append(family)
    clause = "WHERE " + " AND ".join(where) if where else ""
    total = connection.execute(
        f"SELECT COUNT(*) FROM qualification q {clause}", values
    ).fetchone()[0]
    columns = (
        f"q.id, q.name, q.family, q.grade, q.managing_body, q.ministry, q.status, "
        f"{website_column}, q.registered_on, s.source_url, "
        "EXISTS(SELECT 1 FROM exam_event e WHERE e.qualification_id=q.id) AS has_schedule"
    )
    event_columns = {row[1] for row in connection.execute("PRAGMA table_info(exam_event)")}
    exact_basis = (
        "AND COALESCE(schedule_year_basis, '')<>'official_preannouncement_window'"
        if "schedule_year_basis" in event_columns else ""
    )
    complete_dates = (
        "MIN(CASE WHEN registration_start IS NOT NULL "
        "AND registration_end IS NOT NULL AND result_date IS NOT NULL "
        "THEN 1 ELSE 0 END)"
        if {"registration_start", "registration_end", "result_date"} <= event_columns
        else "1"
    )
    upcoming = (
        "WITH upcoming AS (SELECT qualification_id, MIN(exam_start) AS next_exam, "
        f"{complete_dates} AS all_dates_published "
        "FROM exam_event WHERE qualification_id IS NOT NULL AND exam_start>=? "
        "AND (exam_end IS NULL OR exam_end>=exam_start) "
        "AND (result_date IS NULL OR result_date>=exam_start) "
        f"{exact_basis} GROUP BY qualification_id) "
    )
    today = date_today()
    featured_from = (
        "FROM upcoming u CROSS JOIN qualification q "
        "JOIN source_dataset s ON s.id=q.source_id "
        "WHERE q.id=u.qualification_id AND " + " AND ".join(where)
    )
    featured_total = connection.execute(
        upcoming + "SELECT COUNT(*) " + featured_from, [today, *values]
    ).fetchone()[0]
    offset = (page - 1) * limit
    items = []
    if offset < featured_total:
        has_annual = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='private_acquisition_evidence'"
        ).fetchone() is not None
        annual_join = (
            "LEFT JOIN private_acquisition_evidence annual "
            "ON annual.qualification_id=q.id " if has_annual else ""
        )
        annual_count = "COALESCE(annual.annual_reported_count,0)" if has_annual else "0"
        ranked_from = featured_from.replace(
            "WHERE q.id=u.qualification_id", annual_join + "WHERE q.id=u.qualification_id"
        )
        featured_rank = (
            "CASE q.id " + " ".join("WHEN ? THEN ?" for _ in FEATURED_QUALIFICATION_IDS)
            + " ELSE 100 END"
        )
        rank_values = [value for rank, identifier in enumerate(FEATURED_QUALIFICATION_IDS)
                       for value in (identifier, rank)]
        featured_sql = (
            upcoming + f"SELECT {columns} " + ranked_from +
            " ORDER BY CASE q.family WHEN 'national_technical' THEN 0 "
            "WHEN 'national_professional' THEN 1 WHEN 'private' THEN 2 ELSE 3 END, "
            f"{featured_rank}, u.all_dates_published DESC, "
            f"{annual_count} DESC, u.next_exam, q.name COLLATE NOCASE, q.id "
            "LIMIT ? OFFSET ?"
        )
        items.extend(dict(row) for row in connection.execute(
            featured_sql, [today, *values, *rank_values, limit, offset]
        ))
    if len(items) < limit:
        remaining = limit - len(items)
        plain_offset = max(0, offset - featured_total)
        plain_sql = (
            upcoming + f"SELECT {columns} FROM qualification q "
            "JOIN source_dataset s ON s.id=q.source_id "
            f"{clause} AND q.id NOT IN (SELECT qualification_id FROM upcoming) "
            "ORDER BY q.name COLLATE NOCASE, q.family, q.grade, q.id "
            "LIMIT ? OFFSET ?"
        )
        items.extend(dict(row) for row in connection.execute(
            plain_sql, [today, *values, remaining, plain_offset]
        ))
    items = [{**item, "has_schedule": bool(item["has_schedule"])} for item in items]
    return {"items": enrich_qualification_items(connection, items), "total": total, "page": page, "limit": limit}


def quality_issue(event: dict) -> str | None:
    exam_start = event.get("exam_start")
    exam_end = event.get("exam_end")
    registration_start = event.get("registration_start")
    registration_end = event.get("registration_end")
    result_date = event.get("result_date")
    if exam_start and exam_end and exam_end < exam_start:
        return "시험 종료일이 시작일보다 빠릅니다"
    if registration_start and registration_end and registration_end < registration_start:
        return "접수 종료일이 시작일보다 빠릅니다"
    if result_date and exam_start and result_date < exam_start:
        return "합격 발표일이 시험일보다 빠릅니다"
    return None


def event_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    # Mark only fields absent from a checked official annual notice.
    # Other missing fields still need confirmation.
    unpublished_fields_by_source = {
        "aice-2027-official-notice": ["result_date"],
        "kstqb-2026-2027-annual": ["result_date"],
        "history-exam-2027-notice": ["result_date"],
        "public-2028-csat-date": ["registration_start", "registration_end"],
        "public-2029-csat-date": ["registration_start", "registration_end"],
    }
    item["unpublished_date_fields"] = [
        field for field in unpublished_fields_by_source.get(item["source_id"], [])
        if not item.get(field)
    ]
    if item["source_id"] == "history-exam-2027-notice":
        raw = json.loads(item["raw_payload_json"])
        if raw.get("registration_weekday_conflict"):
            item["schedule_note"] = (
                "공식 공고의 제85회 정기 접수 날짜와 요일이 일치하지 않아 "
                "접수 기간은 확정 표시하지 않았습니다. 원문을 확인해 주세요."
            )
    elif item["source_id"] == "qnet-2027-professional-preannouncement":
        item["schedule_note"] = (
            "종목별 정확한 시험일은 공개되지 않았습니다. 이 날짜는 2027년 "
            "사전공고의 전체 시험 기간이며, 최종 시행계획을 확인해 주세요."
            if item.get("phase_raw") == "종목별 분산 시행기간" else
            "2027년 국가전문자격시험 사전공고 일정입니다. 최종 시행계획에서 "
            "날짜와 시험장이 달라질 수 있으므로 종목별 공식 공고를 확인해 주세요."
        )
    elif item["source_id"] == "qnet-2027-heritage-craft-windows":
        item["schedule_note"] = (
            "이 날짜 범위는 국가유산수리기능자 해당 회차의 사전공고 시험 기간입니다. "
            "이 종목의 정확한 시험일과 시험장은 아직 공개되지 않았습니다."
        )
    elif item["source_id"] == "qnet-2027-third-written-practical":
        item["schedule_note"] = (
            "이 날짜와 시각은 제3회 필답형 실기 구성요소입니다. "
            "작업형 등 다른 구성요소의 응시일은 별도로 확인해 주세요."
        )
    elif item["source_id"] == "kywa-2027-youth-worker-grade2-review":
        item["schedule_note"] = (
            "2027년 청소년지도사 2급은 필기·면접시험 대신 서류심사로 검정합니다. "
            "3월 3일~12일은 서류 제출 및 심사 기간이며, 서류는 등기우편으로 제출합니다."
        )
    item.pop("raw_payload_json", None)
    issue = quality_issue(item)
    item["quality_issue"] = issue
    item["needs_review"] = issue is not None
    return item


def detail_event_order(event: dict) -> tuple[int, int]:
    """Future exams first, then exams in progress, then recent history."""
    day = event.get("exam_start") or event.get("registration_start") or ""
    end = event.get("exam_end") or event.get("exam_start") or event.get("registration_end") or day
    number = int(day.replace("-", "")) if day else 0
    if day > date_today():
        return (0, number)
    if end >= date_today():
        return (1, -number)
    return (2, -number)


def qualification_detail(connection: sqlite3.Connection, identifier: str,
                         search_query: str = "") -> dict | None:
    row = connection.execute(
        "SELECT q.*, s.title AS source_title, s.provider AS source_provider, "
        "s.source_url, s.retrieved_at_kst AS source_retrieved_at_kst "
        "FROM qualification q JOIN source_dataset s ON s.id=q.source_id "
        f"WHERE q.id=? AND {visible_qualification_sql(connection)}",
        (identifier,),
    ).fetchone()
    if row is None:
        return None
    qualification = enrich_qualification_items(connection, [dict(row)],
                                              search_query=search_query)[0]
    events = [event_dict(event) for event in connection.execute(
        "SELECT e.*, s.source_url FROM exam_event e "
        "JOIN source_dataset s ON s.id=e.source_id "
        "WHERE e.qualification_id=? "
        "ORDER BY CASE WHEN COALESCE(e.exam_end,e.exam_start)>=? THEN 0 ELSE 1 END, "
        "CASE WHEN COALESCE(e.exam_end,e.exam_start)>=? THEN e.exam_start END ASC, "
        "e.exam_start DESC",
        (identifier, date_today(), date_today()),
    )]
    identity = qnet_identity(connection, qualification)
    live_result = LIVE_SCHEDULES.lookup(*identity, years_to_check()) if identity else None
    qualification["qnet_live_lookup_attempted"] = bool(identity and LIVE_SCHEDULES.key)
    if live_result and live_result.status == "live":
        live_years = live_event_years(live_result)
        checked_years = {str(year) for year in live_result.years}
        retained = []
        for event in events:
            year = event.get("schedule_year")
            future = (event.get("exam_end") or event.get("exam_start") or "") >= date_today()
            if year in live_years and not future:
                continue
            if year in live_years and any(
                    same_exam_sitting(event, current) for current in live_result.events):
                continue
            if future and year in checked_years:
                note = ("이 회차 또는 시험 단계는 Q-Net API에 없어 공식 공고 일정을 표시합니다."
                        if year in live_years else "공식 공고 일정")
                previous = event.get("schedule_note")
                event["schedule_note"] = f"{previous} {note}" if previous else note
            retained.append(event)
        events = retained
        events.extend({
            **event,
            "qualification_id": identifier,
            "qualification_name": qualification["name"],
            "retrieved_at_kst": live_result.checked_at_kst,
        } for event in live_result.events)
    events.sort(key=detail_event_order)
    grade = (numeric_grade(search_query)
             if qualification["family"] in {"private", "national_professional"} else None)
    apply_schedule_lookup(connection, qualification, identity, live_result, grade,
                          aice_requested_grade(identifier, search_query))
    details = [dict(item) for item in connection.execute(
        "SELECT label, content FROM qualification_detail WHERE qualification_id=? ORDER BY source_row",
        (identifier,),
    )]
    certificate_issuance = []
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='certificate_issuance'"
    ).fetchone():
        certificate_issuance = [dict(item) for item in connection.execute(
            "SELECT exam_year, issue_start, source_id, source_record_url "
            "FROM certificate_issuance WHERE qualification_id=? "
            "ORDER BY issue_start DESC",
            (identifier,),
        )]
    acquisition_method = next(
        (detail["content"] for detail in details if detail["label"] == "취득방법"), None
    )
    name_history = former_names(connection, identifier)
    changed_in_2026 = any(
        "ARTL_SEQ=5246924" in item["source_url"] for item in name_history
    )
    qnet_row = connection.execute(
        "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=? LIMIT 1",
        (identifier,),
    ).fetchone()
    qnet_detail_url = (
        f"https://www.q-net.or.kr/crf005.do?id=crf00503&jmCd={qnet_row[0]}"
        if qnet_row else None
    )
    acquisition_needs_recheck = changed_in_2026 and bool(acquisition_method)
    if acquisition_needs_recheck:
        acquisition_method = None
    training = [dict(item) for item in connection.execute(
        "SELECT source_qualification_code, standard_version, training_goal, "
        "total_training_hours, effective_on FROM training_standard "
        "WHERE qualification_id=? ORDER BY effective_on DESC LIMIT 5",
        (identifier,),
    )]
    ncs_total = connection.execute(
        "SELECT COUNT(*) FROM ncs_qualification_unit WHERE qualification_id=?", (identifier,)
    ).fetchone()[0]
    ncs = [dict(item) for item in connection.execute(
        "SELECT ability_unit_code, ability_unit_name, ability_unit_type_name, "
        "minimum_training_hours, source_qualification_code "
        "FROM ncs_qualification_unit WHERE qualification_id=? "
        "ORDER BY ability_unit_type_code, ability_unit_name LIMIT 30",
        (identifier,),
    )]
    source_ids = {qualification["source_id"]}
    source_ids.update(event["source_id"] for event in events)
    source_ids.update(item["source_id"] for item in certificate_issuance)
    if training:
        source_ids.add("15137956")
    if ncs:
        source_ids.add("15157045")
    placeholders = ",".join("?" for _ in source_ids)
    sources = [dict(source) for source in connection.execute(
        f"SELECT id, title, provider, source_url, retrieved_at_kst FROM source_dataset "
        f"WHERE id IN ({placeholders}) ORDER BY title", tuple(source_ids)
    )]
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='qualification_overview_evidence'"
    ).fetchone():
        overview_source = connection.execute(
            "SELECT source_title, source_url, reviewed_on "
            "FROM qualification_overview_evidence WHERE qualification_id=?",
            (identifier,),
        ).fetchone()
        if overview_source and not any(
                source["source_url"] == overview_source["source_url"] for source in sources):
            sources.append({
                "id": f"overview:{identifier}",
                "title": overview_source["source_title"],
                "provider": "",
                "source_url": overview_source["source_url"],
                "retrieved_at_kst": overview_source["reviewed_on"],
            })
    if live_result and live_result.status == "live" and not any(
        source["source_url"] == LIVE_SOURCE_URL for source in sources
    ):
        sources.append({
            "id": "qnet-integrated-live",
            "title": "Q-Net 국가자격 시험일정 조회 서비스",
            "provider": "한국산업인력공단",
            "source_url": LIVE_SOURCE_URL,
            "retrieved_at_kst": live_result.checked_at_kst,
        })
    institution_evidence = VERIFIED_INSTITUTIONS.get(identifier)
    if (institution_evidence
            and institution_evidence["name"] == qualification["name"]
            and institution_evidence["institution"] == qualification.get("managing_body")
            and not any(source["source_url"] == institution_evidence["source_url"]
                        for source in sources)):
        sources.append({
            "id": f"verified-institution:{identifier}",
            "title": institution_evidence["source_title"],
            "provider": institution_evidence["provider"],
            "source_url": institution_evidence["source_url"],
        })
    return {
        "qualification": qualification,
        "former_names": name_history,
        "exam_events": events,
        "certificate_issuance": certificate_issuance,
        "qualification_details": details,
        "study_summary": {
            "acquisition_method": acquisition_method,
            "acquisition_needs_recheck": acquisition_needs_recheck,
            "current_qnet_url": qnet_detail_url,
            "training_standards": training,
            "ncs_units": ncs,
            "ncs_unit_count": ncs_total,
        },
        "sources": sources,
    }


def exams(connection: sqlite3.Connection, query: dict[str, list[str]]) -> dict:
    year = param(query, "year", "2026")
    if year and (len(year) != 4 or not year.isdigit()):
        raise ValueError("year must be four digits")
    phase = param(query, "phase", "all") or "all"
    if phase != "all" and phase not in PHASES:
        raise ValueError("Unknown exam phase")
    search = param(query, "q")[:120]
    upcoming = param(query, "upcoming") == "1"
    page = integer_param(query, "page", 1, 100_000)
    limit = integer_param(query, "limit", 20, 50)
    where = [f"(e.qualification_id IS NULL OR {visible_qualification_sql(connection)})"]
    values: list[object] = []
    if year:
        where.append("e.schedule_year=?")
        values.append(year)
    if phase != "all":
        where.append("e.phase=?")
        values.append(phase)
    if upcoming:
        where.append("e.exam_start>=?")
        values.append(date_today())
    clause = "WHERE " + " AND ".join(where) if where else ""
    sql = (
        f"SELECT e.*, s.source_url FROM exam_event e "
        f"JOIN source_dataset s ON s.id=e.source_id "
        f"LEFT JOIN qualification q ON q.id=e.qualification_id {clause} "
        "ORDER BY CASE WHEN e.exam_start>=? THEN 0 ELSE 1 END, "
        "CASE WHEN e.exam_start>=? THEN e.exam_start END ASC, e.exam_start DESC, e.id"
    )
    order_values = [*values, date_today(), date_today()]
    matched_aliases: dict[str, tuple[str, str]] = {}
    if search:
        matches = search_matches(connection, search)
        matching_ids = {match["id"] for match in matches}
        matched_aliases = {
            match["id"]: (match["matched_alias"], match["matched_alias_kind"])
            for match in matches if match["matched_alias"]
        }
        rows = [row for row in connection.execute(sql, order_values)
                if row["qualification_id"] in matching_ids
                or name_matches(row["qualification_name"], search)]
        total = len(rows)
        rows = rows[(page - 1) * limit:page * limit]
    else:
        total = connection.execute(
            f"SELECT COUNT(*) FROM exam_event e LEFT JOIN qualification q "
            f"ON q.id=e.qualification_id {clause}", values
        ).fetchone()[0]
        rows = connection.execute(
            sql + " LIMIT ? OFFSET ?", [*order_values, limit, (page - 1) * limit]
        )
    items = [event_dict(row) for row in rows]
    for item in items:
        alias = matched_aliases.get(item["qualification_id"])
        item["matched_alias"] = alias[0] if alias else None
        item["matched_alias_kind"] = alias[1] if alias else None
    return {"items": items, "total": total, "page": page, "limit": limit}


def api_payload(path: str, query: dict[str, list[str]]) -> tuple[HTTPStatus, dict]:
    """Serve the same read-only API from the local and deployment servers."""
    if path == "/api/health":
        return HTTPStatus.OK, {"status": "ok", "database": DATABASE.exists()}
    if not DATABASE.exists():
        return HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Database is missing"}
    with closing(connect()) as connection:
        if path == "/api/stats":
            payload = stats(connection)
        elif path == "/api/qualifications":
            payload = qualifications(connection, query)
        elif path.startswith("/api/qualifications/"):
            identifier = unquote(path.removeprefix("/api/qualifications/"))
            payload = qualification_detail(connection, identifier, param(query, "q")[:120])
            if payload is None:
                return HTTPStatus.NOT_FOUND, {"error": "Qualification not found"}
        elif path == "/api/exams":
            payload = exams(connection, query)
        else:
            return HTTPStatus.NOT_FOUND, {"error": "API endpoint not found"}
    return HTTPStatus.OK, payload


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory: str, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def json_response(self, status: HTTPStatus, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        if not path.startswith("/api/"):
            return super().do_GET()
        try:
            query = parse_qs(parsed.query, keep_blank_values=True)
            status, payload = api_payload(path, query)
            return self.json_response(status, payload)
        except ValueError as exc:
            return self.json_response(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception:
            logging.exception("Request failed")
            return self.json_response(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not DATABASE.exists():
        parser.error(f"Database not found: {DATABASE}")
    if not PUBLIC.exists():
        parser.error(f"Frontend directory not found: {PUBLIC}")
    handler = partial(Handler, directory=str(PUBLIC))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"Local service: http://127.0.0.1:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
