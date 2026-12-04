"""Rebuild a source-pinned audit of ten undated PQI private credentials.

This script reads the shared catalog but never writes to it. It saves the
official PQI HTML and exact-registration course pages as audit evidence.
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3

import bs4
import requests


ROOT = pathlib.Path(__file__).resolve().parent
RAW = ROOT / "raw"
IDS = (
    "P:2016-003205", "P:2017-000681", "P:2016-003203",
    "P:2016-002983", "P:2019-002049", "P:2018-001749",
    "P:2017-001038", "P:2017-004205", "P:2017-003360",
    "P:2017-001042",
)
COURSE_URLS = {
    "P:2019-002049": ("issuer", "https://nile-edu.net/home/curriculum/info.php?item=612"),
    "P:2017-003360": ("operator", "https://www.korea-edu.net/home/curriculum/info.php?item=448"),
    "P:2017-001042": ("operator", "https://www.korea-edu.net/home/curriculum/info.php?item=393"),
}
NOTICE_URL = "https://nile-edu.net/home/customer/notice_list.php?board_key=0"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; qualification-schedule-audit/1.0)"}


def snapshot(url: str, name: str) -> tuple[dict, str]:
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    body = response.content
    path = RAW / name
    path.write_bytes(body)
    return {
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
    }, body.decode("utf-8", errors="replace")


def row_value(soup: bs4.BeautifulSoup, label: str) -> str:
    for th in soup.find_all("th"):
        if th.get_text(" ", strip=True) == label:
            td = th.find_next_sibling("td")
            if td is not None:
                return td.get_text(" ", strip=True)
    raise AssertionError(f"PQI row missing: {label}")


def collect_one(q: dict, acquired: dict) -> dict:
    reg = q["registration_number"]
    acq = acquired[reg]
    assert q["status"] == "등록완료" and acq["list_count_2025"] > 1000
    pqi, html = snapshot(
        acq["detail_url"],
        f"private_fourth10_pqi_{reg.replace('-', '_')}_20261205_agent.html",
    )
    soup = bs4.BeautifulSoup(html, "html.parser")
    assert row_value(soup, "등록번호") == reg
    issuer = row_value(soup, "자격발급기관")
    assert q["managing_body"] in issuer
    schedule = row_value(soup, "검정시행일정")
    assert not schedule, (reg, schedule)
    pqi.update({
        "registration_matched": True,
        "issuer_name": q["managing_body"],
        "published_exam_schedule": schedule,
        "listed_homepage": row_value(soup, "홈페이지"),
    })
    result = {
        "qualification_id": q["id"],
        "name": q["name"],
        "issuer": q["managing_body"],
        "acquisitions_2025": acq["list_count_2025"],
        "catalog_future_events": q["future_events"],
        "pqi_source": pqi,
    }
    if q["id"] in COURSE_URLS:
        role, url = COURSE_URLS[q["id"]]
        source, course_html = snapshot(
            url, f"private_fourth10_{role}_{reg.replace('-', '_')}_20261205_agent.html"
        )
        text = bs4.BeautifulSoup(course_html, "html.parser").get_text(" ", strip=True)
        assert re.search(re.escape(reg[:4]) + r"\s*-\s*" + re.escape(reg[5:]), text)
        assert q["managing_body"] in text
        assert "온라인 시험" in text or "온라인시험" in text
        source.update({
            "registration_matched": True,
            "issuer_name_matched": True,
            "online_exam_stated": True,
            "future_calendar_date_present": bool(re.search(r"2026\s*[.\-/]\s*12|2027\s*[.\-/]\s*\d", text)),
        })
        assert not source["future_calendar_date_present"], (reg, url)
        result[f"{role}_source"] = source
        result["status"] = (
            "individual_online_exam_no_common_day" if role == "issuer"
            else "operator_online_exam_no_issuer_calendar"
        )
        result["finding"] = (
            "Exact-registration course page describes an online examination after individual course attendance. "
            "No common future exam or remaining result day is published."
            if role == "issuer" else
            "Separate training operator names the exact registration and issuing body and describes an "
            "online examination after individual course attendance. PQI has no issuer homepage or dated calendar."
        )
    else:
        result["status"] = (
            "exact_issuer_calendar_unpublished" if q["website"]
            else "issuer_calendar_unavailable"
        )
        result["finding"] = (
            "PQI has a blank calendar. The PQI-listed issuer's public notice list has no exact-registration "
            "future exam notice; similarly named credentials from other issuers were not substituted. "
            "Exam mode for this registration is unverified."
            if q["website"] else
            "PQI has a blank calendar and lists no issuer website. No exact-registration future exam "
            "notice was found; exam mode is unverified."
        )
    return result


def main() -> None:
    RAW.mkdir(exist_ok=True)
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    acquired_data = json.loads((ROOT / "audit_pqi_acquisition_2025.json").read_text(encoding="utf-8"))
    acquired = {row["registration_number"]: row for row in acquired_data["details"]}
    qualifications = []
    for qid in IDS:
        q = connection.execute(
            "SELECT id,name,managing_body,status,website,registration_number FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        assert q is not None, qid
        d = dict(q)
        d["future_events"] = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-05' OR result_date>='2026-12-05')",
            (qid,),
        ).fetchone()[0]
        assert d["future_events"] == 0
        qualifications.append(d)
    connection.close()
    notice, notice_html = snapshot(NOTICE_URL, "private_fourth10_nile_notice_20261205_agent.html")
    notice_text = bs4.BeautifulSoup(notice_html, "html.parser").get_text(" ", strip=True)
    assert "2026" not in notice_text and "2027" not in notice_text
    notice["future_calendar_notice_found"] = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(collect_one, q, acquired) for q in qualifications]
        checked = [future.result() for future in futures]
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Fourth cohort of ten distinct current PQI private qualifications, 2025 acquisitions >1000, no saved event on/after 2026-12-05.",
        "checked_count": len(checked),
        "new_confirmed_exam_or_result_events": 0,
        "shared_db_modified": False,
        "shared_issuer_sources": [notice],
        "checked": checked,
        "method_limit": "An empty PQI schedule or absence of an exact issuer notice does not prove no exam exists. Individual online course exams do not have a universal date. Counts are issuer-reported 2025 acquisitions, not verified lifetime totals; 2025 count >1000 logically establishes lifetime count >1000 if accurate.",
    }
    path = ROOT / "audit_private_fourth10_20261205_agent.json"
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(path), "checked": len(checked), "statuses": [x["status"] for x in checked], "raw": 1+len(checked)+len(COURSE_URLS)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
