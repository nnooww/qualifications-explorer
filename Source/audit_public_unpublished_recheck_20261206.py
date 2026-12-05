"""Recheck two public-exam gaps against official pages without changing the catalog.

The sources below support only the observed publication state. A 2027 content
plan for the GED is not an exam timetable, and KIIP's dynamic list cannot prove
that a new examination schedule does not exist.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw" / "public_unpublished_recheck_20261206"
AUDIT = ROOT / "audit_public_unpublished_recheck_20261206.json"
PAGES = {
    "incheon_ged_notices": "https://jci.ice.go.kr/ice/na/ntt/selectNttList.do?bbsId=1776&mi=10988",
    "chungbuk_ged_notices": "https://news.cbe.go.kr/cbe/na/ntt/selectNttList.do?bbsId=1800&mi=11704",
    "socinet_kiip_notices": "https://www.socinet.go.kr/soci/comm/board/FormatBoardList.jsp?q_global_menu_id=S_AN_FORMAT",
}


def fetch_page(name: str, url: str) -> dict:
    response = requests.get(url, timeout=25)
    response.raise_for_status()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_DIR / f"{name}.html"
    raw_path.write_bytes(response.content)
    visible_text = " ".join(
        BeautifulSoup(response.content, "html.parser").get_text(" ", strip=True).split()
    )
    return {
        "url": url,
        "raw_path": raw_path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "http_status": response.status_code,
        "contains_2027_content_plan": "2027" in visible_text and "출제 계획" in visible_text,
        "contains_2027_exam_plan_heading": (
            "2027년도 제1회" in visible_text and "검정고시 시행" in visible_text
        ),
        "visible_text_extractable": len(visible_text) > 500,
    }


def main() -> None:
    checked_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    pages = {name: fetch_page(name, url) for name, url in PAGES.items()}
    for name in ("incheon_ged_notices", "chungbuk_ged_notices"):
        if not pages[name]["contains_2027_content_plan"]:
            raise ValueError(f"Expected 2027 GED content-plan heading absent: {name}")

    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    try:
        plan = connection.execute(
            "SELECT source_url, raw_path, sha256 FROM source_dataset "
            "WHERE id='public-2026-kiip-final-rounds'"
        ).fetchone()
        if plan is None:
            raise ValueError("Missing saved official 2026 KIIP plan")
        plan_path = ROOT / plan[1]
        if hashlib.sha256(plan_path.read_bytes()).hexdigest() != plan[2]:
            raise ValueError("Archived official 2026 KIIP plan hash mismatch")
        last_kiip = connection.execute(
            "SELECT id, round_label, exam_start, result_date FROM exam_event "
            "WHERE qualification_id='PUBLIC:kiip-permanent' "
            "ORDER BY exam_start DESC LIMIT 1"
        ).fetchone()
    finally:
        connection.close()

    payload = {
        "checked_at_kst": checked_at,
        "database_written": False,
        "ged": {
            "qualification_ids": [
                "PUBLIC:ged-elementary", "PUBLIC:ged-middle", "PUBLIC:ged-high"
            ],
            "finding": "2027년 출제 계획 공지만 확인; 조회한 공식 공고 목록 첫 화면에는 2027년 제1회 시행일·접수일 공고가 없음",
            "limitation": "두 교육청 공고 목록의 현재 첫 화면만 확인함. 출제 계획은 시험 시행계획이 아니며 다른 지역·추후 공고까지 부정하지 않음.",
            "official_pages": [pages["incheon_ged_notices"], pages["chungbuk_ged_notices"]],
            "prior_2027_content_plan_audit": "audit_ged_2027_unpublished_20261204.json",
        },
        "kiip_permanent": {
            "qualification_id": "PUBLIC:kiip-permanent",
            "last_saved_event": dict(zip(("id", "round_label", "exam_start", "result_date"), last_kiip)) if last_kiip else None,
            "official_2026_annual_plan": {
                "url": plan[0], "raw_path": plan[1], "sha256": plan[2]
            },
            "official_notice_page": pages["socinet_kiip_notices"],
            "finding": "보관한 공식 연간 계획과 저장된 마지막 회차는 2026년 자료. 이번 재조회에서 검증 가능한 2027년 영주용 회차·시험일을 확보하지 못함.",
            "limitation": "사회통합정보망의 동적 공고 목록은 이 HTML 수집만으로 최신 전체 일정을 판독할 수 없으므로 '2027 일정 미공개'라고 단정하지 않음.",
        },
    }
    AUDIT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": AUDIT.name, "checked_at_kst": checked_at,
                      "new_confirmed_dates": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
