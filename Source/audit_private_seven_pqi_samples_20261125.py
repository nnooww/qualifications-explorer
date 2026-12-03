"""Pin PQI detail evidence for seven large private issuers and name collisions."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "audit_private_seven_pqi_samples_20261125.json"
ISSUERS = (
    "한국직업능력진흥원 주식회사",
    "한국직업평가진흥협회",
    "국제능력교육원주식회사",
    "한국인재교육진흥원",
    "한국지식자원개발원 주식회사",
    "한국강사지도자협회",
    "명지대학교",
)
EXTRA_CODES = {"2022-001987", "2026-000888", "2020-001199"}


def fields(soup: BeautifulSoup) -> dict:
    result = {}
    for row in soup.find_all("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        for index in range(0, len(cells) - 1, 2):
            if cells[index].name == "th" and cells[index + 1].name == "td":
                key = cells[index].get_text(" ", strip=True)
                value = cells[index + 1].get_text(" ", strip=True)
                if key in {"자격명", "자격발급기관", "등록번호", "검정시행일정", "기관명",
                           "홈페이지", "대표번호", "주소", "등록자격"} and key not in result:
                    result[key] = value
    return result


def fetch(item: dict) -> dict:
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?searchQulId={item['pqi_detail_id']}"
    try:
        response = requests.get(url, timeout=25)
        response.raise_for_status()
        raw = response.content
        path = ROOT / "raw" / f"private_seven_pqi_{item['registration_number']}_20261125.html"
        path.write_bytes(raw)
        parsed = fields(BeautifulSoup(raw, "html.parser"))
        return {
            "qualification_id": item["id"],
            "catalog_name": item["name"],
            "catalog_issuer": item["managing_body"],
            "registration_number": item["registration_number"],
            "url": url,
            "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "pqi_fields": parsed,
            "identity_verified": parsed.get("등록번호") == item["registration_number"]
            and item["managing_body"] in parsed.get("자격발급기관", ""),
            "schedule_published": bool(parsed.get("검정시행일정")),
        }
    except requests.RequestException as error:
        return {"qualification_id": item["id"], "url": url,
                "status": "inaccessible", "error": str(error)[:240]}


def main() -> None:
    source = json.loads((ROOT / "raw/pqi_current_20261125.json").read_text(encoding="utf-8"))
    detail_by_code = {row["registration_number"]: row["pqi_detail_id"]
                      for row in source["records"] if row.get("pqi_detail_id")}
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        connection.row_factory = sqlite3.Row
        all_rows = []
        counts = {}
        for issuer in ISSUERS:
            rows = list(connection.execute(
                "SELECT id,name,managing_body,registration_number FROM qualification "
                "WHERE family='private' AND status='등록완료' AND managing_body=? "
                "ORDER BY registration_number", (issuer,)))
            counts[issuer] = len(rows)
            all_rows.extend([rows[0], rows[len(rows) // 2], rows[-1]])
        for code in EXTRA_CODES:
            row = connection.execute(
                "SELECT id,name,managing_body,registration_number FROM qualification "
                "WHERE id=?", (f"P:{code}",)).fetchone()
            if row is not None and row["managing_body"] in ISSUERS:
                all_rows.append(row)
    unique = {row["registration_number"]: dict(row) for row in all_rows}
    for code, item in unique.items():
        item["pqi_detail_id"] = detail_by_code[code]
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = sorted(pool.map(fetch, unique.values()), key=lambda x: x["qualification_id"])
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "First, middle, latest current registration per exact issuer plus two ambiguous-name registrations and MJU real estate",
        "current_catalog_counts": counts,
        "samples": results,
        "identity_verified_count": sum(1 for x in results if x.get("identity_verified")),
        "published_schedule_count": sum(1 for x in results if x.get("schedule_published")),
        "failed_count": sum(1 for x in results if x.get("status") == "inaccessible"),
        "caveat": "A blank PQI schedule field in sampled pages does not prove every qualification of an issuer has no exam. Same-name institutions can be distinct; exact registration numbers are retained.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"samples": len(results), "identity_verified": report["identity_verified_count"],
                      "schedules": report["published_schedule_count"],
                      "failed": report["failed_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
