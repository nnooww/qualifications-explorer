"""Audit and optionally import Q-Net's 2027 national professional pre-announcement.

The 2026-11-27 announcement is a preliminary schedule. Its two source files
are pinned to the reviewed HWP and the HTML converted from that HWP. A change
to either file stops the import. Group schedules are applied only to catalog
specialties that the table names as a whole; the heritage-functionary windows
are intentionally not assigned to individual craft specialties.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
HWP = ROOT / "raw/qnet_professional_2027_preplan_20261128.hwp"
HTML = ROOT / "raw/qnet_professional_2027_preplan_20261128.html"
AUDIT = ROOT / "audit_qnet_professional_preplan_2027.json"
HWP_SHA = "3f4bc4568589e5677c73a973b81dfb4d43abd3861136dba3ac2b6d7a435e57cf"
HTML_SHA = "4207667e3ad417cf88cf157015c709a260beb0bcd0e6f8d0883287ddf69e60af"
NOTICE = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282729&BOARD_ID=Q001&gSite=L&id=man00402"
SOURCE_ID = "qnet-2027-professional-preannouncement"
DATE = re.compile(r"(?:(?P<year>2[678])\.)?(?P<month>\d{1,2})\.(?P<day>\d{1,2})")
WEEKDAYS = "월화수목금토일"

EXPECTED_NAMES = {
    "가맹거래사", "감정평가사", "검수사", "검량사", "감정사", "경매사", "경비지도사",
    "경영지도사", "기술지도사", "공인노무사", "공인중개사", "관광통역안내사",
    "관세사", "국내여행안내사", "호텔관리사", "호텔서비스사", "농산물품질관리사",
    "국가유산수리기능자", "국가유산수리기술자", "물류관리사",
    "박물관및미술관준학예사", "변리사", "사회복지사1급", "산업안전지도사",
    "산업보건지도사", "세무사", "소방시설관리사", "손해평가사",
    "수산물품질관리사", "정수시설운영관리사", "주택관리사보", "청소년상담사",
    "청소년지도사1급", "한국어교육능력검정", "행정사",
}
SPECIAL_IDS = {
    "박물관및미술관준학예사": "QN:S:9659",
    "사회복지사1급": "QN:S:9738",
    "주택관리사보": "QN:S:9744",
    "청소년지도사1급": "QN:S:9750",
    "한국어교육능력검정": "QN:S:9660",
}
VARIANT_PREFIXES = {
    "경매사": 6,
    "경영지도사": 5,
    "기술지도사": 3,
    "관광통역안내사": 12,
    "국가유산수리기술자": 6,
    "산업안전지도사": 4,
    "산업보건지도사": 2,
}
EXTRA_VARIANTS = {
    "경비지도사": ("QN:S:9501", "QN:S:9502"),
    "정수시설운영관리사": ("QN:S:9739", "QN:S:9740"),
    "청소년상담사": ("QN:S:9753", "QN:S:9754", "QN:S:9755"),
    "행정사": ("QN:S:9721", "QN:S:9722", "QN:S:9723"),
}
FIRST_STAGE_ONLY = {"QN:S:9705", "QN:S:9729"}


def pinned(path: Path, digest: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Reviewed Q-Net source changed: {path}")
    return data


def expand_table(table) -> list[list[str]]:
    result = []
    pending: dict[int, tuple[str, int]] = {}
    for tr in table.find_all("tr"):
        cells = [""] * 11
        for column, (value, remaining) in list(pending.items()):
            cells[column] = value
            if remaining == 1:
                del pending[column]
            else:
                pending[column] = (value, remaining - 1)
        column = 0
        for tag in tr.find_all(("td", "th"), recursive=False):
            while column < 11 and cells[column]:
                column += 1
            value = tag.get_text(" ", strip=True)
            rowspan, colspan = int(tag.get("rowspan", 1)), int(tag.get("colspan", 1))
            if column + colspan > 11:
                raise ValueError("Q-Net pre-announcement table width changed")
            for offset in range(colspan):
                cells[column + offset] = value
                if rowspan > 1:
                    pending[column + offset] = (value, rowspan - 1)
            column += colspan
        result.append(cells)
    return result


def source_rows() -> dict[str, list[tuple[int, list[str]]]]:
    pinned(HWP, HWP_SHA)
    soup = BeautifulSoup(pinned(HTML, HTML_SHA), "html.parser")
    full_text = soup.get_text(" ", strip=True)
    if ("공고번호 제2026-192호" not in full_text
            or "2026년 11월 27일" not in full_text
            or "최종 시행일정" not in full_text):
        raise ValueError("Q-Net pre-announcement identity or caveat changed")
    tables = soup.find_all("table")
    if len(tables) != 7:
        raise ValueError("Q-Net pre-announcement table count changed")
    rows = expand_table(tables[3])
    if len(rows) != 44 or rows[0][2] != "자격명":
        raise ValueError("Q-Net professional date table changed")
    by_name = defaultdict(list)
    for row_number, row in enumerate(rows[2:], start=1):
        name = re.sub(r" \([12]회차\)$", "", row[2])
        by_name[name].append((row_number, row))
    if set(by_name) != EXPECTED_NAMES or len(by_name) != 35:
        raise ValueError("Q-Net pre-announcement qualification names changed")
    return dict(by_name)


def interval(raw: str) -> tuple[str, str] | None:
    dates = []
    year = 2027
    for match in DATE.finditer(raw):
        if match.group("year"):
            year = 2000 + int(match.group("year"))
        value = date(year, int(match.group("month")), int(match.group("day")))
        suffix = raw[match.end():match.end() + 8]
        weekday = re.match(r"\s*\(\s*([월화수목금토일])\s*\)", suffix)
        if weekday and WEEKDAYS[value.weekday()] != weekday.group(1):
            raise ValueError(f"Q-Net date/weekday conflict: {raw!r}")
        dates.append(value.isoformat())
    if not dates:
        return None
    if len(dates) > 2 or dates[0] > dates[-1]:
        raise ValueError(f"Unexpected Q-Net date interval: {raw!r}")
    return dates[0], dates[-1]


def target_ids(connection: sqlite3.Connection, name: str) -> list[tuple[str, str]]:
    base_id = SPECIAL_IDS.get(name, f"NP:{name}")
    ids = [base_id]
    if name in VARIANT_PREFIXES:
        rows = connection.execute(
            "SELECT id FROM qualification WHERE family='national_professional' "
            "AND status IS NULL AND name LIKE ? ORDER BY id",
            (name + "(%",),
        ).fetchall()
        if len(rows) != VARIANT_PREFIXES[name]:
            raise ValueError(f"Q-Net catalog specialties changed: {name}: {rows}")
        ids += [row[0] for row in rows]
    ids += list(EXTRA_VARIANTS.get(name, ()))
    targets = []
    for identifier in ids:
        row = connection.execute(
            "SELECT name,status FROM qualification "
            "WHERE id=? AND family='national_professional'", (identifier,),
        ).fetchone()
        if row is None or row[1] is not None:
            raise ValueError(f"Q-Net current catalog identity changed: {identifier}")
        targets.append((identifier, row[0]))
    return targets


def stage_specs(name: str, rows: list[tuple[int, list[str]]], all_rows: dict) -> list[dict]:
    first_number, first = rows[0]
    round_name = f"제{first[1]}회" if first[1].isdigit() else "2027년도"
    if name == "정수시설운영관리사":
        return [{"row": n, "round": f"제{r[1]}회", "stage": "1,2차 통합",
                 "registration": r[3], "exam": r[5], "result": r[10], "raw": r}
                for n, r in rows]
    if name == "국가유산수리기능자":
        return [{"row": n, "round": f"2027년 {i}회차", "stage": "종목별 분산 시행기간",
                 "registration": r[3], "exam": r[5], "result": r[6], "raw": r}
                for i, (n, r) in enumerate(rows, 1)]
    final_first_result = next(
        (r[6] for _, r in rows[1:] if "(최)" in r[6]), first[6]
    )
    first_stage = ("1,2차 동시" if "1,2차 동시접수ㆍ시행ㆍ발표" in first[7]
                   else "1차")
    specs = [{"row": first_number, "round": round_name, "stage": first_stage,
              "registration": first[3], "exam": first[5],
              "result": final_first_result, "raw": first}]
    if name in {"산업안전지도사", "산업보건지도사"}:
        second = all_rows["산업안전지도사"][0][1]
        third = all_rows["산업보건지도사"][0][1]
        specs.extend((
            {"row": all_rows["산업안전지도사"][0][0], "round": round_name,
             "stage": "2차", "registration": second[7], "exam": second[9],
             "result": second[10], "raw": second},
            {"row": all_rows["산업보건지도사"][0][0], "round": round_name,
             "stage": "3차", "registration": third[7], "exam": third[9],
             "result": third[10], "raw": third},
        ))
        return specs
    second_exam = interval(first[9])
    if second_exam:
        second_result = next(
            (r[10] for _, r in rows[1:] if "(최)" in r[10]), first[10]
        )
        registration = first[7]
        if "동시접수" in registration:
            registration = first[3]
        specs.append({"row": first_number, "round": round_name, "stage": "2차",
                      "registration": registration, "exam": first[9],
                      "result": second_result, "raw": first})
    if name == "공인노무사":
        third_number, third = rows[1]
        specs.append({"row": third_number, "round": round_name, "stage": "3차",
                      "registration": first[7], "exam": third[9],
                      "result": third[10], "raw": third})
    return specs


def build_events(connection: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    all_rows = source_rows()
    events, skipped = [], []
    seen_ids = set()
    for name, rows in all_rows.items():
        targets = target_ids(connection, name)
        for spec in stage_specs(name, rows, all_rows):
            exam = interval(spec["exam"])
            registration = interval(spec["registration"])
            result = interval(spec["result"])
            if not exam or not result:
                raise ValueError(f"Unparseable Q-Net exam or result: {name}: {spec}")
            for target_id, target_name in targets:
                if target_id in FIRST_STAGE_ONLY and spec["stage"] != "1차":
                    continue
                existing = connection.execute(
                    "SELECT id,source_id FROM exam_event WHERE qualification_id=? "
                    "AND exam_start=? AND exam_end=? AND source_id<>? LIMIT 1",
                    (target_id, *exam, SOURCE_ID),
                ).fetchone()
                if existing:
                    skipped.append({"qualification_id": target_id,
                                    "stage": spec["stage"], "existing_id": existing[0],
                                    "existing_source_id": existing[1]})
                    continue
                key = f"{target_id}:{spec['round']}:{spec['stage']}"
                if key in seen_ids:
                    raise ValueError(f"Duplicate pre-announcement event: {key}")
                seen_ids.add(key)
                qnet = connection.execute(
                    "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=? "
                    "ORDER BY qnet_code LIMIT 1", (target_id,),
                ).fetchone()
                event = empty_event(f"{SOURCE_ID}:{key}", SOURCE_ID,
                                    spec["row"], target_name, {
                                        "official_notice": NOTICE,
                                        "hwp_sha256": HWP_SHA,
                                        "source_table": "2027년도 자격별 시행일정(총괄)",
                                        "preliminary_schedule": True,
                                        "source_row": spec["row"],
                                        "source_cells": spec["raw"],
                                        "stage": spec["stage"],
                                        "subject_sitting_time_unconfirmed": name == "국가유산수리기능자",
                                    })
                event.update(
                    source_record_id=f"Q-Net:2026-192:{spec['row']}:{target_id}:{spec['stage']}",
                    source_record_url=NOTICE,
                    qualification_id=target_id,
                    qualification_code=qnet[0] if qnet else None,
                    qualification_type="국가전문자격",
                    exam_title=(f"2027년 {target_name} {spec['stage']} 사전공고 "
                                "(최종 시행계획 확인 필요)"),
                    exam_kind="국가전문자격시험 사전공고",
                    round_label=f"{spec['round']} {spec['stage']}",
                    phase="unspecified",
                    phase_raw=spec["stage"],
                    schedule_year="2027",
                    schedule_year_basis="official_preannouncement",
                    registration_start=registration[0] if registration else None,
                    registration_end=registration[1] if registration else None,
                    exam_date_raw=spec["exam"],
                    exam_start=exam[0],
                    exam_end=exam[1],
                    result_date=result[-1],
                )
                events.append(event)
    return events, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        events, skipped = build_events(connection)
        report = {
            "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "official_notice": NOTICE,
            "source_modified_at": "2026-11-27",
            "hwp_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
            "hwp_sha256": HWP_SHA,
            "converted_html_sha256": HTML_SHA,
            "qualification_names_in_notice": 35,
            "new_event_count": len(events),
            "already_covered_by_more_specific_source": skipped,
            "events": [{key: item[key] for key in (
                "id", "qualification_id", "round_label", "registration_start",
                "registration_end", "exam_start", "exam_end", "result_date")}
                for item in events],
            "imported": args.do_import,
            "caveat": "Preliminary schedule; final dates and venues require each qualification's later official plan.",
        }
        if args.do_import:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "Q-Net 2027년도 국가전문자격시험 시행일정 사전공고",
                    "provider": "한국산업인력공단",
                    "source_url": NOTICE,
                    "raw_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": report["checked_at_kst"],
                    "source_modified_at": "2026-11-27",
                    "sha256": HWP_SHA,
                    "rows": 35,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({key: report[key] for key in (
            "qualification_names_in_notice", "new_event_count", "imported")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
