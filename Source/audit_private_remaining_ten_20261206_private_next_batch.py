"""Read-only exact-identity check of ten further high-annual private credentials."""

from __future__ import annotations

import concurrent.futures
import gzip
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "private_remaining_ten_20261206_private_next_batch"
OUTPUT = ROOT / "audit_private_remaining_ten_20261206_private_next_batch.json"
PRIOR_NILE = ROOT / "raw" / "private_top15_20261206_private_high_agent"
IDS = (
    "P:2022-005386", "P:2024-005509", "P:2018-000166", "P:2019-002047",
    "P:2017-001044", "P:2017-001042", "P:2017-001041", "P:2016-003236",
    "P:2018-005392", "P:2014-6226",
)
COURSES = {
    "P:2022-005386": ("issuer", "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=84"),
    "P:2024-005509": ("issuer", "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=125"),
    "P:2018-000166": ("training_operator", "https://www.korea-edu.net/home/curriculum/info.php?item=546"),
    "P:2019-002047": ("issuer", "https://nile-edu.net/home/curriculum/info.php?item=611"),
    "P:2017-001044": ("training_operator", "https://www.korea-edu.net/home/curriculum/info.php?item=392"),
    "P:2017-001042": ("training_operator", "https://www.korea-edu.net/home/curriculum/info.php?item=393"),
    "P:2017-001041": ("training_operator", "https://www.korea-edu.net/home/curriculum/info.php?item=602"),
    "P:2018-005392": ("issuer_scheme", "https://www.kca-coffee.org/cms/FrCon/index.do?CONTENTS_NO=1&MENU_ID=2060"),
    "P:2014-6226": ("issuer_scheme", "https://www.kca-coffee.org/cms/FrCon/index.do?CONTENTS_NO=1&MENU_ID=660"),
}
SPACED_REG_IDS = frozenset({
    "P:2018-000166", "P:2019-002047", "P:2017-001044",
    "P:2017-001042", "P:2017-001041",
})
NILE_INDEX = "https://nile-edu.net/home/order/enroll.php?clc=00000"
NILE_NOTICES = "https://nile-edu.net/home/customer/notice_list.php?board_key=0"


def text_of(blob: bytes) -> str:
    return BeautifulSoup(blob, "html.parser").get_text(" ", strip=True)


def matches_registration(text: str, reg: str) -> bool:
    year, serial = reg.split("-")
    return bool(re.search(rf"(?<!\d){year}\s*-\s*{serial}(?!\d)", text))


def fetch(item: tuple[str, str]) -> tuple[str, dict, bytes]:
    key, url = item
    response = requests.get(url, timeout=45)
    response.raise_for_status()
    blob = response.content
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{key}.html"
    path.write_bytes(blob)
    return key, {
        "url": response.url,
        "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "http_status": response.status_code,
        "bytes": len(blob),
    }, blob


def main() -> None:
    db = sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    marks = ",".join("?" * len(IDS))
    rows = {
        row["id"]: dict(row)
        for row in db.execute(
            f"""SELECT q.id, q.name, q.grade, q.managing_body, q.status,
                       a.highest_grade_reported_count, a.detail_url
                FROM qualification q JOIN private_acquisition_evidence a
                  ON a.qualification_id=q.id AND a.period_year=2025
                WHERE q.id IN ({marks})""",
            IDS,
        )
    }
    assert set(rows) == set(IDS)
    assert all(row["status"] == "등록완료" and row["highest_grade_reported_count"] > 1000 for row in rows.values())
    assert not db.execute(
        f"""SELECT 1 FROM exam_event WHERE qualification_id IN ({marks})
            AND COALESCE(exam_end,exam_start)>='2026-12-06' LIMIT 1""",
        IDS,
    ).fetchone()

    urls = {f"pqi_{qid[2:].replace('-', '_')}": row["detail_url"] for qid, row in rows.items()}
    urls.update({f"course_{qid[2:].replace('-', '_')}": url for qid, (_, url) in COURSES.items()})
    urls.update({"nile_index": NILE_INDEX, "nile_notices": NILE_NOTICES})
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        fetched = {key: (meta, blob) for key, meta, blob in pool.map(fetch, urls.items())}

    nile_index = text_of(fetched["nile_index"][1])
    nile_notices = text_of(fetched["nile_notices"][1])
    assert "한국자격검정진흥원" in nile_index and "공지사항 4건" in nile_notices
    category_paths = sorted(PRIOR_NILE.glob("nile_category_*.html.gz"))
    assert len(category_paths) == 23
    categories = [text_of(gzip.decompress(path.read_bytes())) for path in category_paths]

    findings = []
    for qid in IDS:
        row = rows[qid]
        reg = qid[2:]
        pqi_meta, pqi_blob = fetched[f"pqi_{reg.replace('-', '_')}"]
        pqi = text_of(pqi_blob)
        assert matches_registration(pqi, reg) and row["name"] in pqi and row["managing_body"] in pqi
        assert f"{row['highest_grade_reported_count']:,}" in pqi
        schedule_label = BeautifulSoup(pqi_blob, "html.parser").find(
            string=lambda value: value and value.strip() == "검정시행일정"
        )
        assert schedule_label is not None and schedule_label.find_next("td") is not None
        assert not schedule_label.find_next("td").get_text(" ", strip=True)

        if qid in COURSES:
            role, _ = COURSES[qid]
            course_meta, course_blob = fetched[f"course_{reg.replace('-', '_')}"]
            course = text_of(course_blob)
            assert matches_registration(course, reg), qid
            if qid in SPACED_REG_IDS:
                year, serial = reg.split("-")
                assert not re.search(re.escape(reg), course), qid
                assert re.search(rf"자격증\s*정식\s*등록번호\s*[:：]?\s*{year}\s+-\s+{serial}", course), qid
                assert row["name"] in course and row["grade"] in course, qid
            if role in {"issuer", "training_operator"}:
                issuer_marker = row["managing_body"] if "미래사회" not in row["managing_body"] else "미래사회교육재단"
                assert issuer_marker in course, qid
                assert re.search(r"온라인\s*시험", course), qid
                status = "과정별 온라인 시험"
                if qid in SPACED_REG_IDS:
                    finding = ("The course page names the qualification, grade and registration with spaces around "
                               "the hyphen; after whitespace normalization it matches PQI. It names the issuer "
                               "and describes an online exam, but no shared future exam date. The training "
                               "operator is not treated as the issuer.")
                else:
                    finding = "The course page names the PQI registration and issuer and describes an online exam, but no shared future exam date."
            else:
                assert "한국커피협회" in course and ("교육기관" in course or "교육과정" in course)
                status = "교육기관별 평가"
                finding = "The issuer describes an accredited-education assessment pathway, not a shared future exam round. Class days and separate barista exam calendars are excluded."
            course_source = {"role": role, **course_meta}
            if qid in SPACED_REG_IDS:
                course_source["registration_number_as_printed"] = reg.replace("-", " - ")
                course_source["registration_match"] = "whitespace-normalized from course qualification detail"
                course_source["issuer_named_on_page"] = row["managing_body"]
        else:
            assert qid == "P:2016-003236"
            assert not matches_registration(nile_index, reg)
            assert not any(matches_registration(text, reg) for text in categories)
            status = "아직 확인 못함"
            finding = "The issuer's current index and 23 linked categories omit this exact registration; the generic FAQ cannot establish its current exam mode or date."
            course_source = None
        findings.append({
            "qualification_id": qid,
            "registration_number": reg,
            "name": row["name"],
            "issuer": row["managing_body"],
            "registered_grades": row["grade"],
            "pqi_2025_largest_single_grade_acquisitions": row["highest_grade_reported_count"],
            "pqi_source": pqi_meta,
            "pqi_exam_schedule_field": "",
            "course_or_scheme_source": course_source,
            "recommended_display_state": status,
            "future_importable_exam_events": 0,
            "finding": finding,
        })

    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Ten distinct private qualifications with 2025 high-grade counts and no saved future exam",
        "checked_count": len(findings),
        "new_importable_exam_events": 0,
        "shared_db_modified": False,
        "threshold_limit": "PQI 2025 annual grade acquisitions prioritize inspection but are not an official cumulative acquirer count; no annual substitute was used.",
        "nile_index_source": fetched["nile_index"][0],
        "nile_notice_source": fetched["nile_notices"][0],
        "prior_same_day_nile_category_count": len(category_paths),
        "prior_same_day_nile_category_audit": "audit_private_top15_no_future_20261206_private_high_agent.json",
        "qualification_findings": findings,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": OUTPUT.name, "checked": len(findings), "raw_sources": len(urls), "future_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
