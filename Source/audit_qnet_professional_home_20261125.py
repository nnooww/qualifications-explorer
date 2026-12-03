"""Audit undated Q-Net professional codes against pinned official group homes.

    python audit_qnet_professional_home_20261125.py --collect
    python audit_qnet_professional_home_20261125.py

The first invocation stores public Q-Net homepage HTML once. Later runs read
those snapshots so the 2026-11-25 findings remain reproducible. No event is
inserted unless an exact future exam day is verified separately.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
ORIGINAL = ROOT / "audit_qnet_missing_live_20261125.json"
OUTPUT = ROOT / "audit_qnet_professional_home_20261125.json"
RAW_DIR = ROOT / "raw" / "qnet_professional_group_homes_20261125"
HERITAGE_PDF = ROOT / "raw" / "qnet_2027_heritage_functionary_preliminary_20261125.pdf"
HERITAGE_PDF_SHA = "0bd189cd76dfe91611bb7a26955f92823f96278a61c012162d2a3c6b4deebd80"
HERITAGE_NOTICE = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5278924&BOARD_ID=Q001&gId=43&gSite=L&id=man00402"
CUTOFF = "2026-11-25"

# Every name is the title of a separate official Q-Net professional home.
GROUPS = {
    "가맹거래사": "07", "감정사": "64", "감정평가사": "60",
    "검량사": "63", "검수사": "62", "경매사": "46",
    "경비지도사": "09", "경영지도사": "49", "공인중개사": "08",
    "관광통역안내사": "37", "관세사": "24", "기술지도사": "50",
    "농산물품질관리사": "45", "국가유산수리기능자": "43",
    "국가유산수리기술자": "42", "물류관리사": "61",
    "박물관 및 미술관 준학예사": "35", "산업보건지도사": "57",
    "산업안전지도사": "56", "세무사": "22",
    "소방시설관리사": "34", "소방안전교육사": "33",
    "손해평가사": "73", "수산물품질관리사": "72",
    "주택관리사보": "59", "청소년지도사": "66",
    "한국어교육능력검정시험": "36", "행정사": "31",
}

HERITAGE_FIRST = {
    "대목수", "소목수", "가공석공", "쌓기석공", "드잡이공", "번와와공",
    "제작와공", "한식미장공", "목조각공", "석조각공", "조경공", "세척공",
    "훈증공", "식물보호공", "실측설계사보", "온돌공", "철물공",
    "박제및표본제작공",
}
HERITAGE_SECOND = {"도금공", "모사공", "보존처리공", "칠공", "표구공", "화공"}
DATE_RANGE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})\s*~\s*(\d{4})\.(\d{2})\.(\d{2})$")


def group_for(name: str) -> str:
    if name in GROUPS:
        return name
    if name == "박물관및미술관준학예사":
        return "박물관 및 미술관 준학예사"
    if name in ("기계경비지도사", "일반경비지도사"):
        return "경비지도사"
    if name == "1급 청소년지도사":
        return "청소년지도사"
    for group in (
        "관광통역안내사", "국가유산수리기능자", "국가유산수리기술자",
        "경매사", "경영지도사", "기술지도사", "산업안전지도사",
        "산업보건지도사",
    ):
        if name.startswith(group + "("):
            return group
    if name.endswith("행정사"):
        return "행정사"
    raise ValueError(f"Unmapped Q-Net professional qualification: {name}")


def group_url(gid: str) -> str:
    return f"https://www.q-net.or.kr/man001.do?gId={gid}&gSite=L"


def raw_path(gid: str) -> Path:
    return RAW_DIR / f"qnet_professional_group_{gid}.html"


def collect_one(item: tuple[str, str]) -> tuple[str, int]:
    name, gid = item
    target = raw_path(gid)
    if target.exists():
        return name, len(target.read_bytes())
    response = requests.get(group_url(gid), timeout=25)
    response.raise_for_status()
    content = response.content
    page = BeautifulSoup(content, "html.parser")
    if not page.title or page.title.get_text(" ", strip=True) != f"Q-Net {name}":
        raise ValueError(f"Official Q-Net page identity mismatch: {name}")
    target.write_bytes(content)
    return name, len(content)


def period(value: str) -> tuple[str, str]:
    match = DATE_RANGE.fullmatch(value)
    if not match:
        raise ValueError(f"Unexpected Q-Net exam period {value!r}")
    y1, m1, d1, y2, m2, d2 = match.groups()
    return f"{y1}-{m1}-{d1}", f"{y2}-{m2}-{d2}"


def source_record(name: str, gid: str) -> dict:
    path = raw_path(gid)
    content = path.read_bytes()
    page = BeautifulSoup(content, "html.parser")
    if not page.title or page.title.get_text(" ", strip=True) != f"Q-Net {name}":
        raise ValueError(f"Pinned Q-Net homepage identity mismatch: {name}")
    tabs = [a.get_text(" ", strip=True) for a in page.select("ul.mTab a")]
    schedule_tabs = page.select(".contTab")
    if len(tabs) != len(schedule_tabs) or not tabs:
        raise ValueError(f"Q-Net tabs/layout changed for {name}")
    records = []
    for label, tab in zip(tabs, schedule_tabs):
        values = {}
        for item in tab.select(".mBox .cont"):
            key, value = item.select_one(".cont_tit"), item.select_one(".date")
            if key and value:
                values[key.get_text(" ", strip=True)] = value.get_text(" ", strip=True)
        if "시험일정" not in values:
            raise ValueError(f"Q-Net exam day missing for {name}: {label}")
        start, end = period(values["시험일정"])
        records.append({"round_stage": label, "exam_start": start, "exam_end": end,
                        "registration": values.get("접수기간"),
                        "result": values.get("합격자발표기간")})
    notices = []
    for link in page.find_all("a", href=re.compile("goList")):
        title = link.get_text(" ", strip=True)
        match = re.search(r"goList\('(\d+)'", link.get("href", ""))
        if match and "2027" in title:
            notices.append({
                "title_on_home": title,
                "official_notice_url": (
                    "https://www.q-net.or.kr/man004.do?"
                    f"ARTL_SEQ={match.group(1)}&BOARD_ID=Q001&gId={gid}&gSite=L&id=man00402"
                ),
            })
    return {
        "group": name, "g_id": gid, "url": group_url(gid),
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(content).hexdigest(),
        "schedule_tabs": records, "visible_2027_notices": notices,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Download missing official group-home snapshots")
    args = parser.parse_args()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if args.collect:
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(collect_one, GROUPS.items()))
    if hashlib.sha256(HERITAGE_PDF.read_bytes()).hexdigest() != HERITAGE_PDF_SHA:
        raise ValueError("The manually read official heritage preliminary PDF changed")
    sources = {name: source_record(name, gid) for name, gid in GROUPS.items()}
    original = json.loads(ORIGINAL.read_text(encoding="utf-8"))
    entries = [row for row in original["results"]
               if row["id"].startswith("NP:") or row["id"].startswith("QN:S:")]
    if len(entries) != 85:
        raise ValueError(f"Expected 85 undated national-professional IDs, got {len(entries)}")
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        mappings = {
            qid: (code, qname, qtype)
            for code, qid, qname, qtype in connection.execute(
                "SELECT qnet_code, qualification_id, qnet_name, qnet_qualgbcd "
                "FROM qnet_catalog_map WHERE family='national_professional'"
            )
        }
    rows = []
    for entry in entries:
        qid, name = entry["id"], entry["name"]
        group = group_for(name)
        code, qnet_name, qtype = mappings[qid]
        if qtype != "S" or any(e["qualification_code"] != code for e in entry["live_events"]):
            raise ValueError(f"Q-Net code/qualification mismatch: {qid}")
        source = sources[group]
        future_tabs = [tab for tab in source["schedule_tabs"] if tab["exam_end"] >= CUTOFF]
        if group == "청소년지도사":
            if name != "1급 청소년지도사" or [tab["round_stage"] for tab in future_tabs] != ["34회 면접"]:
                raise ValueError("The youth-leader grade and stage require re-review")
            status = "first_grade_written_past_group_interview_other_grades"
            detail = ("2026 Q-Net homepage has a December interview, but the official Youth Framework Act "
                      "exam table assigns the 1st grade written examination only; the interview belongs "
                      "to other grades. No exact next 1st-grade written day is published here.")
        elif future_tabs:
            raise ValueError(f"New future Q-Net exam day needs exact code review: {qid}: {future_tabs}")
        elif group == "국가유산수리기능자":
            match = re.fullmatch(r"국가유산수리기능자\((.+)\)", name)
            if not match:
                raise ValueError(f"Heritage trade not recognized: {name}")
            trade = match.group(1)
            if trade in HERITAGE_FIRST:
                status = "2027_preliminary_april_mid_no_exact_day"
                detail = "Official Q-Net preliminary PDF schedules this exact trade for mid-April 2027; exact exam and registration dates will be announced later."
            elif trade in HERITAGE_SECOND:
                status = "2027_preliminary_late_june_early_july_no_exact_day"
                detail = "Official Q-Net preliminary PDF schedules this exact trade for late June to early July 2027; exact exam and registration dates will be announced later."
            else:
                raise ValueError(f"Heritage trade missing from official PDF transcription: {trade}")
        else:
            status = "latest_qnet_home_exam_past_2027_exact_day_unannounced"
            detail = ("All currently listed Q-Net group-home exam stages ended before 2026-11-25. "
                      "No exact future day for this code was published on the checked group home.")
        row = {
            "id": qid, "name": name, "qnet_code": code,
            "qnet_name": qnet_name, "qnet_qualgbcd": qtype,
            "qnet_group": group, "status": status, "finding": detail,
            "checked_official_url": source["url"],
            "checked_source_sha256": source["sha256"],
            "group_schedule_tabs": source["schedule_tabs"],
        }
        if group == "국가유산수리기능자":
            row["additional_official_notice"] = HERITAGE_NOTICE
            row["additional_source_sha256"] = HERITAGE_PDF_SHA
        if group == "청소년지도사":
            row["additional_official_rule"] = "https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=157074249&gubun="
        rows.append(row)
    if len({row["id"] for row in rows}) != 85 or len({row["qnet_code"] for row in rows}) != 85:
        raise ValueError("Q-Net professional IDs or codes are not one-to-one")
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "85 undated national-professional Q-Net mapped IDs from audit_qnet_missing_live_20261125.json",
        "counts": {"scope": len(rows),
                   "official_home_exam_stage_still_future": 0,
                   "preliminary_2027_month_only": sum("2027_preliminary" in x["status"] for x in rows),
                   "exact_future_day_found_and_imported": 0,
                   "individual_ids_without_official_group_check": 0},
        "sources": list(sources.values()),
        "heritage_preliminary_pdf": {"official_notice_url": HERITAGE_NOTICE,
                                     "raw_path": str(HERITAGE_PDF.relative_to(ROOT)).replace("\\", "/"),
                                     "sha256": HERITAGE_PDF_SHA,
                                     "first_round_18_trades": sorted(HERITAGE_FIRST),
                                     "second_round_6_trades": sorted(HERITAGE_SECOND),
                                     "manual_image_review": True},
        "qualifications": rows,
        "limitation": ("A Q-Net group home describes the currently displayed exam cycle, and this sweep does not "
                       "prove that an exact future day is absent from every other notice or future update. "
                       "The 2027 heritage PDF supplies only month-level windows, so none was converted "
                       "into an invented exact date. 2026-12 and 2027-01/02 result-publication periods "
                       "on homepages are not examination days."),
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
