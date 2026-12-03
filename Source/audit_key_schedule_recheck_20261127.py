"""Read-only recheck of major November 25 official schedule pages."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
TODAY = datetime.now(KST).date().isoformat()
SPECS = [
    ("hanc_notice", "http://hanc.co.kr/service/bbs/board.php?bo_table=c_notice&wr_id=63", "raw/hanc_2026_q4_notice_20261125.html", "utf-8"),
    ("hanc_poster", "http://hanc.co.kr/service/data/editor/2607/thumb-c4f90bbb074df4dfc33b31f7d307e9e6_1785216593_8333_835x1181.jpg", "raw/hanc_2026_q4_schedule_20261125.jpg", None),
    ("mju_realestate", "https://gsre.mju.ac.kr/gsre/12540/subview.do", "raw/private_seven_mju_realestate_20261125.html", "utf-8"),
    ("kma_climate", "https://www.kma.or.kr/usrs/eduRegMgnt/eduRegInfoDetailForm.do?CRSCD=&CRSSEQ_ID=129415&mkey=36333&p_crscd=&p_crsseq_id=129415&p_ctgry_id=565&p_edutype_cd=002&p_hmpgcd=30&p_view_type=S", "raw/kma_climate_2026_dec_20261125.html", "utf-8"),
    ("topas_reservation", "https://www.topasweb.com/user/subj/SubjSeqUserList.do?searchEduCategoryCd=DAAA03", "raw/topas_online_test_20261125.html", "utf-8"),
    ("coffee_grade1_annual", "https://www.caea.or.kr/pc/i_html/sub3_menu_3.php?part_idx=42", "raw/private_next_coffee_grade1_annual_20261125.html", "euc-kr"),
    ("coffee_grade2_annual", "https://www.caea.or.kr/pc/i_html/sub3_menu_3.php?part_idx=52", "raw/private_next_coffee_grade2_annual_20261125.html", "euc-kr"),
    ("coffee_grade1_practical", "https://www.ekcba.or.kr/pc/html/sub2_menu_1_2.php", "raw/private_next_coffee_grade1_practical_20261125.html", "euc-kr"),
    ("coffee_grade2_practical", "https://www.ekcba.or.kr/pc/html/sub2_menu_1_1.php", "raw/private_next_coffee_grade2_practical_20261125.html", "euc-kr"),
]
MARKERS = {
    "hanc_notice": ["2026년 10월, 11월, 12월 서울/경상 시험일정안내", "thumb-c4f90bbb074df4dfc33b31f7d307e9e6_1785216593_8333_835x1181.jpg"],
    "mju_realestate": ["2026-000888", "2027. 1. 16.", "2026. 11. 16.", "11. 30."],
    "kma_climate": ["2026-12-10 ~ 2026-12-11", "기후공시전문가 자격시험", "2025-007288"],
    "topas_reservation": ["Online Test 신청", "항공예약 2급"],
}


def plain(content: bytes, encoding: str | None) -> str:
    page = BeautifulSoup(content.decode(encoding or "utf-8", errors="replace"), "html.parser")
    return re.sub(r"\s+", " ", page.get_text(" ", strip=True))


def fetch(spec: tuple) -> tuple[dict, bytes | None]:
    name, url, raw_path, encoding = spec
    old = (ROOT / raw_path).read_bytes()
    item = {
        "name": name, "url": url, "pinned_path": raw_path,
        "pinned_sha256": hashlib.sha256(old).hexdigest(),
    }
    try:
        if name.startswith("coffee_grade") and "annual" in name:
            # This issuer returns "잘못된 접근입니다" to a direct URL fetch.
            # Its own home-page session and referer expose the published plan.
            homepage = "https://www.caea.or.kr/pc/"
            with requests.Session() as session:
                session.headers.update({"User-Agent":
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"})
                session.get(homepage, timeout=15)
                response = session.get(url, timeout=25, headers={"Referer": homepage})
        else:
            response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        content = response.content
        item.update(http_status=response.status_code, final_url=response.url,
                    current_sha256=hashlib.sha256(content).hexdigest(),
                    current_bytes=len(content), raw_bytes_equal=content == old)
        if content != old:
            suffix = ".html" if encoding else ".jpg"
            snapshot = ROOT / "raw" / f"recheck_20261127_{name}{suffix}"
            # Other importers pin the first recheck bytes by SHA-256. A later
            # audit must not silently overwrite their source snapshot.
            if snapshot.exists() and snapshot.read_bytes() != content:
                snapshot = ROOT / "raw" / (
                    f"recheck_20261127_{name}_{item['current_sha256'][:12]}{suffix}"
                )
            if not snapshot.exists():
                snapshot.write_bytes(content)
            item["current_raw_path"] = str(snapshot.relative_to(ROOT)).replace("\\", "/")
        if encoding:
            old_text = plain(old, encoding)
            now_text = plain(content, encoding)
            item["visible_text_equal"] = now_text == old_text
            item["visible_text_similarity"] = round(SequenceMatcher(None, old_text, now_text).ratio(), 5)
            item["required_markers_present"] = {
                marker: marker in content.decode(encoding, errors="replace") or marker in now_text
                for marker in MARKERS.get(name, [])
            }
            if name.startswith("coffee_grade") and "annual" in name:
                item["schedule_available"] = "잘못된 접근" not in now_text and "회" in now_text
        return item, content
    except requests.RequestException as exc:
        item["error"] = f"{type(exc).__name__}: {exc}"
        return item, None


def main() -> None:
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(fetch, SPECS))
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        stored_topas = {
            row[0]: {"exam_start": row[1], "exam_start_time": row[2]}
            for row in connection.execute(
                "SELECT source_record_id,exam_start,exam_start_time FROM exam_event "
                "WHERE source_id=? AND exam_start>=?",
                ("topas-reservation-online-test-20261125", TODAY),
            )
        }
    output = []
    for (item, content) in fetched:
        name = item["name"]
        if content is not None and name == "topas_reservation":
            current_ids = set(re.findall(rb"fnCmdView\(this, '([A-Z0-9]+)'\)", content))
            current_ids = {value.decode("ascii") for value in current_ids}
            item["stored_future_sessions"] = len(stored_topas)
            item["stored_future_ids_still_listed"] = len(current_ids & stored_topas.keys())
            item["stored_future_ids_not_listed"] = sorted(stored_topas.keys() - current_ids)
        output.append(item)
    target = ROOT / "audit_key_schedule_recheck_20261127.json"
    target.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "meaning": "Changed HTML bytes alone do not establish a schedule change. The coffee annual pages were rechecked via an issuer-homepage session and referer.",
        "pages": output,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "pages": [{k: v for k, v in item.items() if k in {
            "name", "raw_bytes_equal", "visible_text_equal", "visible_text_similarity",
            "required_markers_present", "schedule_available", "stored_future_sessions",
            "stored_future_ids_still_listed", "stored_future_ids_not_listed", "error",
        }} for item in output],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
