"""Recheck every active Q-Net gap against the official live schedule API.

The 2027 national heritage craft dates in the preannouncement are ranges
covering several occupations. They are not individual qualification dates.
This audit reads the catalogue and API and does not change the catalogue.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "web"))
from live_schedule import LIVE_SCHEDULES, SOURCE_URL  # noqa: E402

RAW = ROOT / "raw" / "qnet_remaining_gap_20261206_qnet_next_batch"
OUTPUT = ROOT / "audit_qnet_remaining_gap_20261206_qnet_next_batch.json"
KST = timezone(timedelta(hours=9))
TODAY = datetime.now(KST).date().isoformat()
SOURCES = {
    "heritage_home": "https://www.q-net.or.kr/man001.do?gId=43&gSite=L",
    "heritage_preannouncement": "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5278924&BOARD_ID=Q001&gId=43&gSite=L&id=man00402",
    "professional_preannouncement": "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282729&BOARD_ID=Q001&gSite=L&id=man00402",
    "technical_plan": "https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752",
    "consumer_counselor": "https://www.q-net.or.kr/crf005.do?gId=&gSite=Q&id=crf00503s02&jmCd=9537&jmInfoDivCcd=B0&seriesCd=03",
}


def current_gaps() -> list[dict]:
    coverage = json.loads((ROOT / "schedule_coverage_audit.json").read_text(encoding="utf-8"))
    with sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True) as db:
        result = []
        for row in coverage["national_without_saved_future_exam"]:
            mapped = db.execute(
                "SELECT qnet_code,qnet_name,qnet_qualgbcd FROM qnet_catalog_map WHERE qualification_id=?",
                (row["id"],),
            ).fetchone()
            if mapped is None:
                continue
            result.append({"qualification_id": row["id"], "qualification_name": row["name"],
                           "qnet_code": mapped[0], "qnet_name": mapped[1],
                           "qnet_kind": mapped[2],
                           "preliminary_window_only": row["preliminary_window_only"]})
    if len(result) != 35 or len({r["qnet_code"] for r in result}) != 35:
        raise ValueError("Q-Net gap set changed; review scope before using this audit")
    return result


def lookup(row: dict) -> dict:
    result = LIVE_SCHEDULES.lookup(row["qnet_code"], row["qnet_kind"], (2026, 2027))
    future = [event for event in result.events
              if (event.get("exam_end") or event.get("exam_start") or "") >= TODAY]
    return {**row, "api_status": result.status, "api_checked_at_kst": result.checked_at_kst,
            "future_api_events": future, "api_reason": result.reason}


def snapshot(name: str, url: str) -> dict:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; research audit)"})
    with urlopen(request, timeout=25) as response:
        data = response.read(12_000_001)
        status = response.status
        final_url = response.url
    if len(data) > 12_000_000 or status != 200:
        raise RuntimeError(f"Unexpected official source response: {name}")
    path = RAW / f"{name}.html"
    path.write_bytes(data)
    return {"url": url, "response_url": final_url, "status": status,
            "raw_file": path.relative_to(ROOT).as_posix(),
            "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main() -> None:
    if not LIVE_SCHEDULES.key:
        raise RuntimeError("Official API key is not configured")
    gaps = current_gaps()
    RAW.mkdir(parents=True, exist_ok=True)
    sources = {name: snapshot(name, url) for name, url in SOURCES.items()}
    checks = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(lookup, row): row["qualification_id"] for row in gaps}
        for future in as_completed(jobs):
            checks.append(future.result())
            print(f"{len(checks)}/{len(gaps)} {jobs[future]}", flush=True)
    checks.sort(key=lambda row: (row["qnet_kind"], row["qnet_name"], row["qnet_code"]))
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "shared_database_modified": False,
        "source": SOURCE_URL,
        "years_checked": [2026, 2027],
        "qnet_visible_gap_count": len(checks),
        "preliminary_window_count": sum(r["preliminary_window_only"] for r in checks),
        "no_window_count": sum(not r["preliminary_window_only"] for r in checks),
        "api_failures": sum(r["api_status"] != "live" for r in checks),
        "new_future_event_count": sum(len(r["future_api_events"]) for r in checks),
        "interpretation": (
            "Heritage preliminary periods do not determine an individual examination date. "
            "A live API response with no future record does not prove no future exam; "
            "the saved official issuer notices still define the display state."
        ),
        "official_public_sources": sources,
        "qualifications": checks,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"gap": len(checks), "preliminary": audit["preliminary_window_count"],
                      "new_future_events": audit["new_future_event_count"],
                      "failures": audit["api_failures"]}))


def verify() -> None:
    audit = json.loads(OUTPUT.read_text(encoding="utf-8"))
    gaps = current_gaps()
    checks = audit["qualifications"]
    assert {row["qualification_id"] for row in checks} == {
        row["qualification_id"] for row in gaps}
    assert audit["qnet_visible_gap_count"] == len(checks) == 35
    assert audit["preliminary_window_count"] == sum(
        row["preliminary_window_only"] for row in checks) == 24
    assert audit["no_window_count"] == 11
    assert audit["api_failures"] == sum(row["api_status"] != "live" for row in checks) == 0
    assert audit["new_future_event_count"] == sum(
        len(row["future_api_events"]) for row in checks) == 0
    for source in audit["official_public_sources"].values():
        file = ROOT / source["raw_file"]
        data = file.read_bytes()
        assert len(data) == source["bytes"]
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
        assert source["status"] == 200
    print("Verified 35 exact Q-Net IDs, 5 official snapshots and no new dated records")


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("Usage: python audit_qnet_remaining_gap_20261206_qnet_next_batch.py [--verify]")
