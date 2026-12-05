"""Check CBAW issuer FAQ for result timing without inventing event dates."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib

import bs4
import requests

from audit_cbaw_coffee_future_20261206_agent import AUDIT_PATH, ROOT, table_rows


FAQ_URL = "https://www.cbaw.co.kr/page/sub5_3.php"
RAW_PATH = pathlib.Path("raw/cbaw_faq_result_timing_20261206_agent.html")
OUTPUT = ROOT / "audit_cbaw_result_publication_20261206_agent.json"


def main() -> None:
    audit = json.loads(AUDIT_PATH.read_text("utf-8"))
    pages = []
    for page in audit["official_calendar_pages"]:
        body = (ROOT / page["raw_path"]).read_bytes()
        assert hashlib.sha256(body).hexdigest() == page["sha256"]
        rows = table_rows(body.decode(page["body_encoding"], errors="replace"))
        assert len(rows) == page["published_rows"]
        assert all(set(row) == {
            "venue", "qualification_phase", "exam_at", "registration_raw",
            "capacity_raw", "fee_raw",
        } for row in rows)
        pages.append({"url": page["url"], "sha256": page["sha256"], "rows": len(rows)})
    response = requests.get(FAQ_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    body = response.content
    (ROOT / RAW_PATH).write_bytes(body)
    text = bs4.BeautifulSoup(body, "html.parser").get_text(" ", strip=True)
    start = text.index("합격자 발표(점수확인)")
    general_rule = text[start:start + 190]
    assert "매주 금요일 오후 2시 이후" in general_rule
    assert "결과 발표는 1주~3주 정도 소요" in general_rule
    out = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": audit["qualification_id"],
        "official_exam_list_pages_checked": pages,
        "official_faq": {
            "url": FAQ_URL,
            "raw_path": RAW_PATH.as_posix(),
            "sha256": hashlib.sha256(body).hexdigest(),
            "bytes": len(body),
            "http_status": response.status_code,
            "result_guidance_excerpt": general_rule,
        },
        "per_session_result_date_found": False,
        "interpretation": "The issuer's exam listing gives examination and application dates, but no result column. Its FAQ gives a weekly Friday-after-14:00 and one-to-three-week general estimate. This does not establish an exact result date for any of the 22 future venue sittings. Keep result_date null and the UI's unconfirmed status.",
        "shared_db_modified": False,
    }
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"checked_issuer_pages": len(pages) + 1, "per_session_result_dates": 0,
                      "faq_sha256": out["official_faq"]["sha256"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
