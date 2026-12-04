"""Verify opened BTF 2026 round-12 courses and their online evaluation.

The default command only validates the pinned official pages and writes an
audit. ``--apply`` imports three grade-specific event windows after exact
PQI identity and current course-opening checks.
Course enrolment and study dates are deliberately not exam or registration
fields: only the issuer's online-evaluation window is an exam event.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HOME = ROOT / "raw" / "btf_issuer_home_20261204_agent.html"
SUMMARY = ROOT / "raw" / "btf_edujikim_summary_20261204_agent.html"
SCHEDULE = ROOT / "raw" / "btf_edujikim_schedule_20261204_agent.html"
AUDIT = ROOT / "audit_btf_edujikim_2026_dec12_agent.json"
SOURCE_ID = "btf-edujikim-2026-round12-online-evaluation"
HOME_URL = "https://www.btf.or.kr/"
SUMMARY_URL = "https://www.edujikim.com/license/summary.asp"
SCHEDULE_URL = "https://www.edujikim.com/license/schedule.asp"
COURSE_SEARCH_URL = "https://www.edujikim.com/Intro/Intro_schedule.asp"
ISSUER_CATALOG = "비티에프푸른나무재단"
ISSUER_OFFICIAL = "BTF 푸른나무재단"
EXPECTED_SHA256 = {
    HOME: "1a32c912a2d163d2cad4d2a79888d5ef226c89535bfd0cd6c2da302de84090d4",
    SUMMARY: "d099baf66ee745ed58e0386c0c5ab406e3cfb3454d449aafeedd89d6f9c035d3",
    SCHEDULE: "ed25627e5acca3ac0739802dccec5798629d80499041e4492bbbd536ebc7c283",
    ROOT / "raw" / "btf_edujikim_course_search_12th_page1_20261204_agent.html": "a0896d17cb7559d30f9bb1550fbbc54a0c66730b15cb5dcce77883fb4e81d953",
    ROOT / "raw" / "btf_edujikim_course_search_12th_page2_20261204_agent.html": "44d4d10f16cf703322077e4691e8b236ab753e18e74c40bf48501c591236383d",
    ROOT / "raw" / "btf_edujikim_course_search_12th_page3_20261204_agent.html": "f94826c57eb3016e00fd8d7ab1a285af1651afb5a767118faf5420e636b4e5e5",
    ROOT / "raw" / "btf_edujikim_course_search_12th_page4_20261204_agent.html": "db8b033da84a7e924904e2afd75bfc1cd60f50688b323fe4365a313724b5f121",
}
COURSE_SEARCH_PAGES = tuple(list(EXPECTED_SHA256)[3:])

# PQI ID -> exact name, official grade text, schedule-table index.
QUALIFICATIONS = {
    "P:2010-0266": ("학교폭력상담사", "1/2/3급", 0),
    "P:2010-0265": ("학교폭력예방교육사", "1/2/3급", 0),
    "P:2012-0918": ("미디어중독상담사", "단일등급", 1),
    "P:2012-1215": ("미디어중독예방교육사", "단일등급", 1),
    "P:2015-004490": ("현장체험학습안전지도사", "2급", 1),
    "P:2015-003279": ("분노조절상담지도사", "2/3급", 1),
}
EXCLUDED_REGISTRATION = "2017-001784"
HEADINGS = (
    "학교폭력상담사 및 학교폭력예방교육사 1/2/3급",
    "미디어중독(상담사, 예방교육사) 및 현장체험학습안전지도사, 분노조절상담지도사",
)
EXPECTED_ROUND = ["12기", "11/1~11/30", "12/1~12/15", "12/1~12/31", "12/15~12/31"]
OPEN_COURSES = {
    "2026 [정규과정] 학교폭력상담사 3급 (12기)_두 과목 이상":
        ("P:2010-0266", "3급", "1169"),
    "2026 [정규과정] 학교폭력예방교육사 1급 (12기)":
        ("P:2010-0265", "1급", "1167"),
    "2026 [정규과정] 학교폭력예방교육사 3급 (12기)":
        ("P:2010-0265", "3급", "1166"),
}


def pinned_soup(path: Path) -> BeautifulSoup:
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != EXPECTED_SHA256[path]:
        raise ValueError(f"Official BTF page differs from reviewed snapshot: {path.name}")
    return BeautifulSoup(content, "lxml")


def official_identity() -> None:
    home = pinned_soup(HOME)
    if not any(
        "자격증" in link.get_text(" ", strip=True)
        and link.get("href") == "https://www.edujikim.com/"
        for link in home.find_all("a", href=True)
    ):
        raise ValueError("BTF issuer site no longer links its Edujikim certificate centre")

    summary = pinned_soup(SUMMARY)
    tables = [table for table in summary.find_all("table") if "제2010-0266호" in table.get_text()]
    if len(tables) != 1:
        raise ValueError("BTF official PQI registration table not found uniquely")
    rows = tables[0].find_all("tr")
    if len(rows) < 8:
        raise ValueError("BTF qualification list is incomplete")
    first = rows[1].find_all(["td", "th"])
    if (
        first[-1].get_text(" ", strip=True) != ISSUER_OFFICIAL
        or first[-1].get("rowspan") != "7"
    ):
        raise ValueError("BTF issuer name does not span the seven official qualifications")
    official = {}
    for row in rows[1:8]:
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"])]
        registration = next(
            (match.group(1) for cell in cells
             if (match := re.fullmatch(r"제(\d{4}-\d{4,6})호", cell))),
            None,
        )
        if registration is None or registration in official:
            raise ValueError(f"Unexpected BTF registration row: {cells}")
        official[registration] = (cells[0], cells[1])
    if set(official) != {qid[2:] for qid in QUALIFICATIONS} | {EXCLUDED_REGISTRATION}:
        raise ValueError("BTF official registration list changed")
    for qid, (name, grade, _) in QUALIFICATIONS.items():
        if official[qid[2:]] != (name, grade):
            raise ValueError(f"BTF/PQI grade or name mismatch: {qid}")


def official_rounds() -> list[dict]:
    schedule = pinned_soup(SCHEDULE)
    tables = schedule.find_all("table")
    if len(tables) != 2:
        raise ValueError("Expected two BTF qualification schedule tables")
    rounds = []
    for index, table in enumerate(tables):
        heading = table.find_previous("h3")
        if heading is None or heading.get_text(" ", strip=True) != HEADINGS[index]:
            raise ValueError(f"BTF qualification schedule scope changed: {index}")
        rows = [
            [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            for tr in table.find_all("tr")
        ]
        if (
            len(rows) != 14
            or rows[2][0] != "2026년 1기"
            or rows[1][:5] != ["기수", "서류접수", "수강신청", "수강기간 (시작~종료)", "온라인평가 및 과제제출"]
            or rows[-1] != EXPECTED_ROUND
        ):
            raise ValueError(f"BTF 2026 round-12 evaluation window changed: {index}")
        rounds.append({
            "table_index": index,
            "heading": HEADINGS[index],
            "round": "2026년 12기",
            "evaluation_start": "2026-12-15",
            "evaluation_end": "2026-12-31",
            "raw_evaluation_window": rows[-1][-1],
        })
    page_text = schedule.get_text(" ", strip=True)
    for footnote in (
        "과제 제출은 학교폭력예방교육사 과정에만 해당합니다.",
        "과제 제출은 미디어중독예방교육사 과정에만 해당합니다.",
    ):
        if footnote not in page_text:
            raise ValueError(f"BTF evaluation scope footnote changed: {footnote}")
    return rounds


def currently_open_courses() -> list[dict]:
    """Check every result page for the issuer's exact ``12기`` search."""
    found = {}
    page_sizes = []
    displayed_numbers = []
    for page_number, path in enumerate(COURSE_SEARCH_PAGES, 1):
        soup = pinned_soup(path)
        rows = []
        for tr in soup.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            if len(cells) >= 8 and cells[0].isdigit():
                rows.append((tr, cells))
        page_sizes.append(len(rows))
        for tr, cells in rows:
            displayed_numbers.append(int(cells[0]))
            title = cells[2]
            if "12기" not in title:
                raise ValueError(f"Non-round-12 course in official filtered results: {title}")
            if not title.startswith("2026 "):
                continue
            if title in found or title not in OPEN_COURSES or cells[6] != "신청중":
                raise ValueError(f"Unexpected opened 2026 round-12 BTF course: {cells}")
            span = tr.find("span", onclick=True)
            match = re.search(r"txtGroupId=(\d+)", span["onclick"] if span else "")
            if match is None or match.group(1) != OPEN_COURSES[title][2]:
                raise ValueError(f"Official course ID changed: {title}")
            qid, grade, group_id = OPEN_COURSES[title]
            found[title] = {
                "qualification_id": qid,
                "grade": grade,
                "course_title": title,
                "course_group_id": group_id,
                "course_search_url": (
                    f"{COURSE_SEARCH_URL}?rSearchGubun=0&rSearchWord=12%EA%B8%B0"
                    f"&txtCurPage={page_number}"
                ),
            }
    if page_sizes != [10, 10, 10, 4] or displayed_numbers != list(range(34, 0, -1)):
        raise ValueError("BTF round-12 course-search pagination is incomplete")
    if set(found) != set(OPEN_COURSES):
        raise ValueError("A current BTF 2026 round-12 course is missing")
    return [found[title] for title in OPEN_COURSES]


def check_catalog(connection: sqlite3.Connection) -> None:
    for qid, (name, _, _) in QUALIFICATIONS.items():
        actual = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (qid, name, "private", ISSUER_CATALOG, "등록완료", qid[2:])
        if actual != expected:
            raise ValueError(f"Current PQI catalog identity changed: {qid}: {actual}")


def make_events(rounds: list[dict], courses: list[dict]) -> list[dict]:
    events = []
    for index, course in enumerate(courses, 1):
        qid = course["qualification_id"]
        grade = course["grade"]
        name, _, table_index = QUALIFICATIONS[qid]
        row = rounds[table_index]
        event = empty_event(
            f"{SOURCE_ID}:{qid[2:]}:{grade}", SOURCE_ID, index, name,
            {"official_schedule": row, "pqi_registration": qid[2:],
             "open_course": course, "official_grade": grade},
        )
        event.update(
            source_record_id=course["course_group_id"],
            source_record_url=SCHEDULE_URL,
            qualification_id=qid,
            qualification_type="등록민간자격",
            exam_title=f"2026년 12기 {name} {grade} 온라인평가",
            exam_kind="온라인 자격평가",
            round_label="2026년 12기",
            phase="unspecified",
            phase_raw="온라인평가",
            schedule_year="2026",
            schedule_year_basis="official_issuer_html",
            exam_date_raw="2026년 12기 온라인평가 12/15~12/31",
            exam_start=row["evaluation_start"],
            exam_end=row["evaluation_end"],
        )
        events.append(event)
    if len(events) != 3 or len({event["qualification_id"] for event in events}) != 2:
        raise ValueError("Expected three opened grades under two BTF qualifications")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    for event in events:
        conflicts = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND source_id<>? "
            "AND exam_start<=? AND COALESCE(exam_end,exam_start)>=? LIMIT 1",
            (event["qualification_id"], SOURCE_ID, event["exam_end"], event["exam_start"]),
        ).fetchone()
        if conflicts:
            raise ValueError(f"Another source already supplies BTF online evaluation: {conflicts}")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "푸른나무재단 교육센터 2026년 12기 민간자격 온라인평가 연간일정",
            "provider": ISSUER_CATALOG,
            "source_url": SCHEDULE_URL,
            "raw_path": str(SCHEDULE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": EXPECTED_SHA256[SCHEDULE],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    official_identity()
    rounds = official_rounds()
    courses = currently_open_courses()
    events = make_events(rounds, courses)
    with closing(sqlite3.connect(
        f"file:{args.database.resolve().as_posix()}?mode={'rw' if args.apply else 'ro'}", uri=True
    )) as connection:
        check_catalog(connection)
        if args.apply:
            import_events(connection, events)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "status": "imported" if args.apply else "verified_not_applied",
        "issuer": ISSUER_CATALOG,
        "issuer_link_url": HOME_URL,
        "registration_url": SUMMARY_URL,
        "schedule_url": SCHEDULE_URL,
        "snapshots": [
            {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": digest}
            for path, digest in EXPECTED_SHA256.items()
        ],
        "round": "2026년 12기",
        "online_evaluation_start": "2026-12-15",
        "online_evaluation_end": "2026-12-31",
        "events": [
            {"qualification_id": event["qualification_id"],
             "qualification_name": event["qualification_name"],
             "grade": courses[index]["grade"],
             "official_course_group_id": courses[index]["course_group_id"],
             "official_course_search_url": courses[index]["course_search_url"],
             "exam_start": event["exam_start"], "exam_end": event["exam_end"]}
            for index, event in enumerate(events)
        ],
        "excluded_registration_without_schedule_scope": EXCLUDED_REGISTRATION,
        "annual_table_only_without_open_2026_round12_course": [
            qid for qid in QUALIFICATIONS
            if qid not in {course["qualification_id"] for course in courses}
        ],
        "limits": [
            "The issuer labels 12/15-12/31 an online evaluation window, not one fixed exam day.",
            "Course application 12/1-12/15 and study 12/1-12/31 are not exam or exam-registration dates.",
            "Only grades in the current 2026 round-12 course search are imported.",
            "The 2027 first round is not published on this 2026 annual schedule.",
        ],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": audit["status"], "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
