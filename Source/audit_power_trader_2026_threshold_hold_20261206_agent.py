"""Audit the upcoming power-trader exam without importing a low-count credential."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz
import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw" / "power_trader_2026_threshold_20261206_agent"
AUDIT = ROOT / "audit_power_trader_2026_threshold_hold_20261206_agent.json"
SOURCES = (
    ("kpx_exam_notice.html", "https://www.kpx.or.kr/board.es?act=view&bid=0042&list_no=78107&mid=a10501010000&nPage=1"),
    ("kpx_exam_plan.pdf", "https://www.kpx.or.kr/boardDownload.es?bid=0042&list_no=78107&seq=2"),
    ("pqi_acquisition.html", "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=104999"),
)


def check_raw() -> dict:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    for item in audit["official_snapshots"]:
        raw = (ROOT / item["raw_path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == item["sha256"]
        assert len(raw) == item["bytes"]

    pdf = fitz.open(RAW_DIR / "kpx_exam_plan.pdf")
    p1 = pdf[0].get_text()
    for token in (
        "2026년 전력거래사 자격시험 시행계획 공고",
        "제2차시험",
        "’26. 11. 19.",
        "’26. 11. 22.",
        "’26. 12. 12.",
        "’27. 1. 8.",
    ):
        assert token in p1, token
    pqi_html = (RAW_DIR / "pqi_acquisition.html").read_bytes().decode("utf-8")
    pqi = " ".join(BeautifulSoup(pqi_html, "html.parser").stripped_strings)
    for token in ("2023-002995", "2025 단일등급 3 331 256 68", "2024 단일등급 2 371 294 126", "2023 단일등급 1 361 264 94"):
        assert token in pqi, token
    return audit


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    snapshots = []
    for filename, url in SOURCES:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        raw = response.content
        if filename.endswith(".pdf"):
            assert raw.startswith(b"%PDF-"), "Official attachment is not a PDF"
        else:
            assert b"Web Page Blocked" not in raw, "Official page blocked"
        (RAW_DIR / filename).write_bytes(raw)
        snapshots.append({
            "raw_path": (RAW_DIR / filename).relative_to(ROOT).as_posix(),
            "url": url,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "status_code": response.status_code,
        })

    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": "P:2023-002995",
        "qualification_name": "전력거래사",
        "registration_number": "2023-002995",
        "existing_exam_events": 0,
        "official_snapshots": snapshots,
        "verified_future_stage": {
            "round": "2026년 제4회",
            "phase": "제2차시험",
            "registration_start": "2026-11-19",
            "registration_end": "2026-11-22",
            "exam_date": "2026-12-12",
            "result_date": "2027-01-08",
            "plan_pdf_page": 1,
            "source": "한국전력거래소 공고 제2026-0001호",
        },
        "acquisition_evidence": {
            "source": "PQI 자격취득현황, 발급기관 직접 입력",
            "years": {"2023": 94, "2024": 126, "2025": 68},
            "reported_sum_through_2025": 288,
            "2026_final_acquisition_count": None,
            "cumulative_unique_acquirers_above_1000_proven": False,
            "limitation": "PQI 자체가 미입력 자료 가능성을 알리며 2026 최종 취득자 수는 아직 표시하지 않음",
        },
        "database_written": False,
        "new_exam_events_imported": 0,
        "decision": "사용자의 누적 취득자 1,000명 초과 기준이 입증되지 않아 새 일정 수입 보류, 기존 자격 유지",
        "kpc_live_page_url": "https://license.kpc.or.kr/nasec/qplus/main.do?qcertiCode=KPX&qtype=qplus",
        "kpc_live_page_access": "web search/open indexed current schedule, requests download blocked; primary KPX PDF independently confirms exam dates",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    check_raw()


if __name__ == "__main__":
    if "--verify" in sys.argv:
        check_raw()
    else:
        capture()
    print(json.dumps({"audit": AUDIT.name, "verified": True}, ensure_ascii=False))
