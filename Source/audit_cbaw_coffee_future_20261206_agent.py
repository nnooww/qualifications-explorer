"""Snapshot CBAW's official venue calendar and verify current PQI identity.

No database writes. Only coffee-barista registration 2019-001960 is selected.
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

from audit_private_fourth10_20261205_agent import row_value


ROOT = pathlib.Path(__file__).resolve().parent
RAW = ROOT / "raw"
AS_OF = "2026-12-06"
QID = "P:2019-001960"
REG = "2019-001960"
ISSUER = "사)월드커피바리스타협회"
LIST_URL = "https://www.cbaw.co.kr/page/sub2_list.php"
PROFILE_URL = "https://www.cbaw.co.kr/page/sub2_1.php"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=62568"
AUDIT_PATH = ROOT / "audit_cbaw_coffee_future_20261206_agent.json"


def save(url: str, path: pathlib.Path) -> tuple[dict, str]:
    r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    body = r.content
    path.write_bytes(body)
    source = {
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "http_status": r.status_code,
        "body_encoding": "utf-8",
    }
    return source, body.decode("utf-8", errors="replace")


def norm(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def table_rows(html: str) -> list[dict]:
    soup = bs4.BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("tr"):
        cells = [norm(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        if len(cells) != 6 or not re.match(r"^20\d{2}-\d\d-\d\d \d\d:\d\d$", cells[2]):
            continue
        rows.append({
            "venue": cells[0],
            "qualification_phase": cells[1],
            "exam_at": cells[2],
            "registration_raw": cells[3],
            "capacity_raw": cells[4],
            "fee_raw": cells[5],
        })
    return rows


def parse_coffee(row: dict) -> dict | None:
    label = row["qualification_phase"]
    match = re.fullmatch(r"커피바리스타 ([12])급 \[(필기|실기)\]", label)
    if not match or row["exam_at"][:10] < AS_OF:
        return None
    assert "\ufffd" not in json.dumps(row, ensure_ascii=False), row
    registration = re.fullmatch(r"(20\d\d-\d\d-\d\d)~(20\d\d-\d\d-\d\d)", row["registration_raw"])
    assert registration, row
    assert registration.group(1) <= registration.group(2) < row["exam_at"][:10], row
    return {
        **row,
        "grade": f"{match.group(1)}급",
        "phase": "written" if match.group(2) == "필기" else "practical",
        "exam_date": row["exam_at"][:10],
        "exam_time": row["exam_at"][11:],
        "registration_start": registration.group(1),
        "registration_end": registration.group(2),
    }


def scan_page(page: int) -> dict:
    url = f"{LIST_URL}?page={page}"
    source, html = save(url, RAW / f"cbaw_coffee_venue_page{page:02}_20261206_agent.html")
    rows = table_rows(html)
    source["published_rows"] = len(rows)
    assert len(rows) == 10, (page, len(rows))
    selected = []
    for ordinal, row in enumerate(rows, 1):
        item = parse_coffee(row)
        if item:
            selected.append({"page": page, "row": ordinal, **item})
    source["selected_future_rows"] = len(selected)
    return {"source": source, "selected": selected}


def unique_sessions(rows: list[dict]) -> list[dict]:
    grouped: dict[tuple, list[dict]] = {}
    for row in rows:
        key = (row["exam_date"], row["exam_time"], row["venue"], row["grade"], row["phase"])
        grouped.setdefault(key, []).append(row)
    sessions = []
    for key, variants in sorted(grouped.items()):
        canonical = min(variants, key=lambda row: (row["registration_start"], row["page"], row["row"]))
        sessions.append({
            "exam_date": key[0], "exam_time": key[1], "venue": key[2],
            "grade": key[3], "phase": key[4],
            "registration_start": min(row["registration_start"] for row in variants),
            "registration_end": max(row["registration_end"] for row in variants),
            "canonical_page": canonical["page"],
            "canonical_row": canonical["row"],
            "official_rows": variants,
        })
    return sessions


def main() -> None:
    RAW.mkdir(exist_ok=True)
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    q = connection.execute(
        "SELECT name,managing_body,status,registration_number FROM qualification WHERE id=?", (QID,)
    ).fetchone()
    assert q == ("커피바리스타", ISSUER, "등록완료", REG), q
    future_count = connection.execute(
        "SELECT count(*) FROM exam_event WHERE qualification_id=? AND exam_start>=?", (QID, AS_OF)
    ).fetchone()[0]
    assert future_count == 0, future_count
    connection.close()

    pqi, pqi_html = save(PQI_URL, RAW / "cbaw_coffee_pqi_20261206_agent.html")
    soup = bs4.BeautifulSoup(pqi_html, "html.parser")
    assert row_value(soup, "등록번호") == REG
    assert ISSUER in row_value(soup, "자격발급기관")
    assert row_value(soup, "홈페이지") == "www.cbaw.co.kr"
    pqi["registration_matched"] = REG
    pqi["issuer_matched"] = ISSUER
    pqi["listed_homepage"] = row_value(soup, "홈페이지")
    acq = json.loads((ROOT / "audit_pqi_acquisition_2025.json").read_text("utf-8"))
    pqi_acq = next(x for x in acq["details"] if x["registration_number"] == REG)
    assert pqi_acq["list_count_2025"] == 1007
    text = soup.get_text(" ", strip=True)
    assert "2025 2급 130 1,021 1,018 952" in text and "2025 1급 18 66 64 55" in text
    threshold_row = "2021 2급 246 1,998 1,970 1,840 93.4"
    assert any(tr.get_text(" ", strip=True) == threshold_row for tr in soup.select("tr"))
    profile, profile_html = save(PROFILE_URL, RAW / "cbaw_coffee_issuer_profile_20261206_agent.html")
    assert REG in profile_html and ISSUER in profile_html and "커피바리스타" in profile_html

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        scanned = list(pool.map(scan_page, range(1, 16)))
    pages = [s["source"] for s in scanned]
    selected = [row for s in scanned for row in s["selected"]]
    sessions = unique_sessions(selected)
    assert len(selected) == 22, len(selected)
    assert len(sessions) == 22, len(sessions)
    assert all(len(s["official_rows"]) == 1 for s in sessions)
    assert any(s["exam_date"] == "2027-01-05" for s in sessions)
    assert all(source["selected_future_rows"] == 0 for source in pages[6:])
    assert {s["phase"] for s in sessions} == {"written", "practical"}
    output = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_kst_date": AS_OF,
        "qualification_id": QID,
        "qualification_name": "커피바리스타",
        "issuer": ISSUER,
        "registration_number": REG,
        "acquisitions_2025_grade2": 952,
        "acquisitions_2025_grade1": 55,
        "acquisitions_2025_total": 1007,
        "acquisition_threshold_evidence": {
            "year": 2021,
            "grade": "2급",
            "acquirers": 1840,
            "pqi_table_row": threshold_row,
        },
        "lifetime_unique_acquirers_lower_bound": 1840,
        "shared_db_modified": False,
        "existing_future_events": future_count,
        "pqi_source": pqi,
        "issuer_profile_source": profile,
        "official_calendar_pages": pages,
        "published_coffee_future_rows": len(selected),
        "unique_coffee_future_sessions": len(sessions),
        "sessions": sessions,
        "scope_note": "Only coffee-barista rows matching grades 1 or 2 and written/practical are included. Latte-art and hand-drip rows in the same issuer calendar are other qualifications. Hamwol High School has separate grade-1 and grade-2 practical sittings at 2026-12-23 09:00; both are retained. Result dates are absent from the checked table and remain null. Pages 1-15 were scanned; pages 7-15 contain no future coffee-barista row.",
    }
    AUDIT_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(AUDIT_PATH), "future_rows": len(selected), "unique_sessions": len(sessions)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
