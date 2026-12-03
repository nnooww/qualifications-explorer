"""Stage four exact transport qualification overviews from official issuers."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "transport_professional_overviews_20261201"
AUDIT = ROOT / "audit_transport_professional_overviews_20261201.json"
SOURCES = (
    {"id": "NP:자동차운전면허", "name": "자동차운전면허", "file": "driving_license.html",
     "url": "https://www.safedriving.or.kr/dtGuide/selectDtGuide16.do?menuCd=MN-PO-1116",
     "evidence": ("운전면허의 종류", "운전할 수 있는 차량"),
     "overview": "면허 종류에 따라 운전할 수 있는 차량의 범위가 정해지는 운전 자격입니다."},
    {"id": "NP:버스운전자격", "name": "버스운전자격", "file": "bus.html",
     "url": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050200",
     "evidence": ("버스운전 자격시험", "사업용(영업용) 여객자동차를 운전하고자 하는 자"),
     "overview": "사업용 여객자동차 운전업무에 필요한 자격으로, 안전운행과 운송서비스를 다룹니다."},
    {"id": "NP:화물운송종사자격", "name": "화물운송종사자격", "file": "freight.html",
     "url": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050300",
     "evidence": ("화물운송종사 자격시험", "사업용(영업용) 화물자동차를 운전하고자 하는 자"),
     "overview": "사업용 화물자동차 운전업무에 필요한 자격으로, 화물취급과 안전운행을 다룹니다."},
    {"id": "NP:택시운전자격", "name": "택시운전자격", "file": "taxi.html",
     "url": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050400",
     "evidence": ("택시운전 자격시험", "택시운수종사자의 자질"),
     "overview": "택시 운수종사자에게 필요한 자격으로, 안전운행과 운송서비스를 다룹니다."},
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def official_text(data: bytes) -> str:
    soup = BeautifulSoup(data, "html.parser")
    for node in soup(["script", "style"]):
        node.decompose()
    return clean(soup.get_text(" ", strip=True))


def fetch(record: dict) -> dict:
    response = requests.get(record["url"], timeout=35,
                            headers={"User-Agent": "Qualifications-catalog/1.0"})
    response.raise_for_status()
    if response.url != record["url"]:
        raise ValueError(f"Official source redirected: {response.url}")
    path = RAW / record["file"]
    path.write_bytes(response.content)
    text = official_text(response.content)
    missing = [phrase for phrase in record["evidence"] if clean(phrase) not in text]
    if missing:
        raise ValueError(f"Official page no longer supports {record['id']}: {missing}")
    return {**record, "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": sha256(response.content), "evidence_found": list(record["evidence"])}


def collect() -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(fetch, SOURCES))
    report = {"checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
              "rows": rows, "applied": False}
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def apply() -> dict:
    report = json.loads(AUDIT.read_text(encoding="utf-8"))
    if len(report["rows"]) != len(SOURCES):
        raise ValueError("Official source audit does not cover all four credentials")
    for record in report["rows"]:
        raw = (ROOT / record["raw_path"]).read_bytes()
        if sha256(raw) != record["sha256"]:
            raise ValueError(f"Official source bytes changed: {record['id']}")
        text = official_text(raw)
        if not all(clean(phrase) in text for phrase in record["evidence"]):
            raise ValueError(f"Official evidence missing: {record['id']}")
    with closing(sqlite3.connect(DB, timeout=60)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for record in report["rows"]:
            current = connection.execute("SELECT name,overview FROM qualification WHERE id=?",
                                         (record["id"],)).fetchone()
            if current != (record["name"], None):
                raise ValueError(f"Catalog identity or blank overview changed: {record['id']}")
        with connection:
            for record in report["rows"]:
                changed = connection.execute("""UPDATE qualification SET overview=?
                    WHERE id=? AND name=? AND NULLIF(TRIM(overview),'') IS NULL""",
                    (record["overview"], record["id"], record["name"]))
                if changed.rowcount != 1:
                    raise ValueError(f"Catalog identity changed during application: {record['id']}")
            if connection.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Broken foreign keys after transport overview import")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Catalog integrity check failed")
    report["applied"] = True
    report["applied_count"] = len(report["rows"])
    report["applied_at_kst"] = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    result = apply() if args.apply else collect()
    print(json.dumps({"audited": len(result["rows"]), "applied": result["applied"]},
                     ensure_ascii=False))
