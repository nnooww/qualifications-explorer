"""Source-pinned seventh audit of current, high-acquisition PQI credentials."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import gzip
import hashlib
import json
import pathlib
import re
import sqlite3

import bs4
import requests

from audit_private_fourth10_20261205_agent import row_value


ROOT = pathlib.Path(__file__).resolve().parent
RAW = ROOT / "raw"
IDS = (
    "P:2020-005716", "P:2018-001151", "P:2018-004718",
    "P:2025-001566", "P:2012-1381", "P:2008-0221",
    "P:2008-0218", "P:2021-005939", "P:2020-004171",
    "P:2019-000525",
)
OFFICIAL = {
    "P:2020-005716": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=690",
    "P:2018-001151": "http://www.nanoedu.kr/bbs/board.php?bo_table=testinfo",
    "P:2018-004718": "https://www.kpga7330.com/park-golf/certification",
    "P:2025-001566": "https://www.psaifreediving.com/",
    "P:2012-1381": "https://www.kapo100.org/page/?M2_IDX=19371&SCL_CODE=8dxb955b",
    "P:2008-0221": "https://license.korcham.net/customer/noticeview.do?num=268906&pg=1",
    "P:2008-0218": "https://license.korcham.net/customer/popupView.do?num=20543",
    "P:2021-005939": "https://ski.sports.or.kr/",
    "P:2020-004171": "https://test.fpkorea.com/schedule/?ct=arps",
    "P:2019-000525": "http://www.bookplays.com/main/?skin=22.html",
}
EXTRA = {
    "korcham_annual_image": "https://license.korcham.net/kor/images/common/img_2027_examschedule01.jpg",
    "kapo_courses": "https://www.kapo100.org/board/list.php?BCL_IDX=1044&M2_IDX=19469",
}
NOTES = {
    "P:2020-005716": (
        "course_assessment_no_common_exam_date",
        "The issuing association identifies registration 2020-005716 for its coffee-management Barista 3rd grade and describes assessment through education institutions. Its separately published Barista 1st/2nd-grade examination dates do not apply to this registration. No exact future day is confirmed.",
    ),
    "P:2018-001151": (
        "listed_joint_issuer_exam_board_empty",
        "PQI lists Nano Mental Arithmetic Co. as a joint issuer, and its public exam-information board has zero posts. No exact future day for registration 2018-001151 is published there.",
    ),
    "P:2018-004718": (
        "qualification_notice_unpublished",
        "The issuing association's certificate guide says qualification-specific examination details are announced separately. No dated future round for this exact 지도자 registration is shown; tournament and referee-training days are different activities.",
    ),
    "P:2025-001566": (
        "issuer_course_site_no_exact_exam_day",
        "The PQI-listed PSAI issuer site lists training courses and certificates, but no dated 2026-12 or 2027/2028 exam for this exact PQI registration is identified. Course dates cannot be substituted.",
    ),
    "P:2012-1381": (
        "education_center_assessment_no_common_day",
        "The association identifies registration 2012-1381 and describes training-center courses with a written assessment. Listed class dates do not establish a common qualification examination day.",
    ),
    "P:2008-0221": (
        "on_demand_center_day_unpublished",
        "The issuer's 2027 annual schedule marks 상공회의소한자 as on-demand. Test openings depend on the test center; the 2027-01-08 general first-test notice is not a center- and credential-specific confirmed sitting.",
    ),
    "P:2008-0218": (
        "month_weekday_rule_no_exact_day",
        "The issuer says 무역영어 runs on Sundays in May, August and November 2027. This is a month/weekday rule, not a booked center-specific day. The general first-test date of 2027-01-08 does not apply to 무역영어.",
    ),
    "P:2021-005939": (
        "different_sports_exam_not_mapped",
        "The PQI-listed ski federation site has no dated 2027 round identified for this exact private Alpine ski instructor registration. National sports-leader exams or ski competitions are different credentials.",
    ),
    "P:2020-004171": (
        "2027_exam_unpublished",
        "The official ARPS page still lists only 2026 rounds. The last exam was 2026-11-21 and result date was 2026-12-03, both past on 2026-12-05. No 2027 exam or remaining result day is published.",
    ),
    "P:2019-000525": (
        "training_dates_not_exam_dates",
        "The issuing association shows future local class sessions, but no separately stated exam or assessment day for this exact PQI registration. Class start/end dates were excluded.",
    ),
}


def fetch(url: str, name: str) -> tuple[dict, str]:
    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    body = response.content
    path = RAW / name
    path.write_bytes(body)
    source = {
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
    }
    if body[:2] == b"\x1f\x8b":
        decoded = gzip.decompress(body)
        decoded_path = path.with_name(path.stem + "_decoded.html")
        decoded_path.write_bytes(decoded)
        source["decoded_raw_path"] = str(decoded_path.relative_to(ROOT)).replace("\\", "/")
        source["decoded_sha256"] = hashlib.sha256(decoded).hexdigest()
        source["decoded_bytes"] = len(decoded)
        source["transport_note"] = "gzip body without Content-Encoding response header"
        body = decoded
    charset = "cp949" if "euc-kr" in response.headers.get("Content-Type", "").lower() else "utf-8"
    source["page_encoding"] = charset
    return source, body.decode(charset, errors="replace")


def collect_one(q: dict, acq: dict) -> dict:
    reg = q["registration_number"]
    pqi, html = fetch(
        acq["detail_url"],
        f"private_seventh10_pqi_{reg.replace('-', '_')}_20261205_agent.html",
    )
    soup = bs4.BeautifulSoup(html, "html.parser")
    assert row_value(soup, "등록번호") == reg
    assert q["managing_body"] in row_value(soup, "자격발급기관")
    schedule = row_value(soup, "검정시행일정")
    assert not schedule, (q["id"], schedule)
    pqi.update({
        "registration_matched": True,
        "issuer_name": q["managing_body"],
        "published_exam_schedule": schedule,
        "listed_homepage": row_value(soup, "홈페이지"),
        "joint_issuer": row_value(soup, "공동발급기관"),
    })
    official, official_html = fetch(
        OFFICIAL[q["id"]],
        f"private_seventh10_issuer_{reg.replace('-', '_')}_20261205_agent.html",
    )
    text = bs4.BeautifulSoup(official_html, "html.parser").get_text(" ", strip=True)
    status, finding = NOTES[q["id"]]
    result = {
        "qualification_id": q["id"],
        "name": q["name"],
        "issuer": q["managing_body"],
        "acquisitions_2025": acq["list_count_2025"],
        "catalog_future_events": q["future_events"],
        "pqi_source": pqi,
        "issuer_source": official,
        "status": status,
        "finding": finding,
    }
    if q["id"] == "P:2020-004171":
        assert "2026-12-03" in text and "2027" not in text
    if q["id"] == "P:2018-001151":
        assert "Total 0건" in text and "게시물이 없습니다" in text
    if q["id"] == "P:2019-000525":
        assert "책놀이지도사" in text and "2026" in text
    if q["id"] == "P:2008-0218":
        assert "2027" in text and "무역영어" in text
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
        assert d["status"] == "등록완료" and acquired[d["registration_number"]]["list_count_2025"] > 1000
        d["future_events"] = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-05' OR result_date>='2026-12-05')",
            (qid,),
        ).fetchone()[0]
        assert d["future_events"] == 0
        qualifications.append(d)
    connection.close()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(collect_one, q, acquired[q["registration_number"]]) for q in qualifications]
        checked = [future.result() for future in futures]
    extras = []
    for name, url in EXTRA.items():
        ext = "jpg" if name.endswith("image") else "html"
        source, _ = fetch(url, f"private_seventh10_{name}_20261205_agent.{ext}")
        extras.append({"kind": name, **source})
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Seventh cohort of ten distinct current PQI private qualifications, 2025 acquisitions >1000, no saved event on/after 2026-12-05.",
        "checked_count": len(checked),
        "new_confirmed_exam_or_result_events": 0,
        "shared_db_modified": False,
        "extra_official_sources": extras,
        "checked": checked,
        "method_limit": "No missing date is inferred from a month/weekday rule, generic first-test day, course opening, sports event, or similarly named issuer. An empty public page does not prove no exam exists. 2025 issuer-reported acquisitions are not verified lifetime totals.",
    }
    path = ROOT / "audit_private_seventh10_20261205_agent.json"
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(path), "checked": len(checked), "new_future_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
