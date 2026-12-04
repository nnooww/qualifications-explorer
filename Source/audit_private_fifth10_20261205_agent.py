"""Audit a fifth cohort of ten high-acquisition, undated PQI credentials."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3

import bs4

from audit_private_fourth10_20261205_agent import row_value, snapshot


ROOT = pathlib.Path(__file__).resolve().parent
IDS = (
    "P:2018-001149", "P:2016-002636", "P:2016-002984",
    "P:2017-001915", "P:2016-003209", "P:2016-003206",
    "P:2016-003204", "P:2016-003234", "P:2016-003207",
    "P:2016-003208",
)
COURSE_ID = "P:2016-003204"
COURSE_URL = "https://nile-edu.net/home/curriculum/info.php?item=670"


def pqi_one(q: dict, acq: dict) -> dict:
    reg = q["registration_number"]
    source, html = snapshot(
        acq["detail_url"],
        f"private_fifth10_pqi_{reg.replace('-', '_')}_20261205_agent.html",
    )
    soup = bs4.BeautifulSoup(html, "html.parser")
    assert row_value(soup, "등록번호") == reg
    assert q["managing_body"] in row_value(soup, "자격발급기관")
    schedule = row_value(soup, "검정시행일정")
    assert not schedule, (q["id"], schedule)
    source.update({
        "registration_matched": True,
        "issuer_name": q["managing_body"],
        "published_exam_schedule": schedule,
        "listed_homepage": row_value(soup, "홈페이지"),
    })
    return {
        "qualification_id": q["id"],
        "name": q["name"],
        "issuer": q["managing_body"],
        "acquisitions_2025": acq["list_count_2025"],
        "catalog_future_events": q["future_events"],
        "pqi_source": source,
    }


def main() -> None:
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    acquired_data = json.loads((ROOT / "audit_pqi_acquisition_2025.json").read_text(encoding="utf-8"))
    acquired = {row["registration_number"]: row for row in acquired_data["details"]}
    qrows = []
    for qid in IDS:
        q = connection.execute(
            "SELECT id,name,managing_body,status,website,registration_number FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        assert q is not None, qid
        d = dict(q)
        assert d["status"] == "등록완료"
        assert acquired[d["registration_number"]]["list_count_2025"] > 1000
        d["future_events"] = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-05' OR result_date>='2026-12-05')",
            (qid,),
        ).fetchone()[0]
        assert d["future_events"] == 0
        qrows.append(d)
    connection.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(pqi_one, q, acquired[q["registration_number"]]) for q in qrows]
        checked = [future.result() for future in futures]

    nile_audit = json.loads((ROOT / "audit_private_fourth10_20261205_agent.json").read_text(encoding="utf-8"))
    nile_notice = nile_audit["shared_issuer_sources"][0]
    assert hashlib.sha256((ROOT / nile_notice["raw_path"]).read_bytes()).hexdigest() == nile_notice["sha256"]
    assert nile_notice["future_calendar_notice_found"] is False
    shared = [nile_notice]

    course, html = snapshot(COURSE_URL, "private_fifth10_issuer_2016_003204_20261205_agent.html")
    text = bs4.BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    assert re.search(r"2016\s*-\s*003204", text)
    assert "한국자격검정진흥원" in text and ("온라인 시험" in text or "온라인시험" in text)
    assert not re.search(r"2026\s*[.\-/]\s*12|2027\s*[.\-/]\s*\d", text)
    course.update({"registration_matched": True, "issuer_name_matched": True, "online_exam_stated": True})
    for row in checked:
        if row["qualification_id"] == COURSE_ID:
            row["issuer_source"] = course
            row["status"] = "individual_online_exam_no_common_day"
            row["finding"] = "Exact-registration issuing-body course states an online examination after individual course attendance. No common future exam or remaining result day is published."
        elif row["qualification_id"] != "P:2018-001149":
            row["status"] = "exact_issuer_calendar_unpublished"
            row["finding"] = "PQI calendar is blank. PQI-listed issuer notice board contains no exact-registration future exam notice. Same-name qualifications with different registration numbers are not substituted; exam mode for this registration is unverified."

    nano_urls = (
        "http://www.nanoedu.kr/bbs/board.php?bo_table=testinfo",
        "http://www.nanoedu.kr/bbs/board.php?bo_table=notice",
    )
    for index, url in enumerate(nano_urls, 1):
        source, html = snapshot(url, f"private_fifth10_nano_{index}_20261205_agent.html")
        text = bs4.BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        assert "Total 0건" in text and "게시물이 없습니다" in text
        source["visible_posts"] = 0
        shared.append(source)
    nano = next(row for row in checked if row["qualification_id"] == "P:2018-001149")
    nano["status"] = "listed_issuer_site_zero_exam_posts"
    nano["finding"] = "PQI calendar is blank. The PQI-listed nanoedu.kr site has no posts in its exam-information or notice boards as of this snapshot. HTTPS certificate validation fails, but HTTP is accessible. The site's exact relationship to this registration is not otherwise shown, so no exam mode or date is inferred."

    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Fifth cohort of ten distinct current PQI private qualifications, 2025 acquisitions >1000, no saved event on/after 2026-12-05.",
        "checked_count": len(checked),
        "new_confirmed_exam_or_result_events": 0,
        "shared_db_modified": False,
        "shared_issuer_sources": shared,
        "checked": checked,
        "method_limit": "Blank PQI schedules and empty public notice lists do not prove an exam does not exist. Annual issuer-reported acquisitions are not all-time distinct holders; 2025 count >1000 implies cumulative >1000 if accurate.",
    }
    path = ROOT / "audit_private_fifth10_20261205_agent.json"
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(path), "checked": len(checked), "raw_sources": 13, "future_dates": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
