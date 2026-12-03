"""Verify Kuksiwon profession descriptions by exact qualification name.

Collection saves official HTML and a reviewable audit. ``--apply`` only fills
still-blank overviews after checking the original bytes and catalog identity.
"""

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
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "kuksiwon_professional_overviews_20261201"
NAV = ROOT / "raw" / "kuksiwon_profession_list_20261201.html"
AUDIT = ROOT / "audit_kuksiwon_professional_overviews_20261201.json"
BASE = "https://www.kuksiwon.or.kr"
LIST_URL = BASE + "/cnt/c_1/view.do?seq=7"
LINK_RE = re.compile(r"^/subcnt/c_\d+/1/view\.do\?seq=7&itm_seq=\d+$")
REVIEWED_SUMMARIES = {
    "의사": "환자를 진료하는 의료인입니다.",
    "치과의사": "치과 진료를 하는 의료인입니다.",
    "한의사": "국가시험과 면허를 거쳐 진료하는 의료인입니다.",
    "간호사": "환자 상태를 살피고 간호하며 치료와 질병 예방에 관해 설명합니다.",
    "조산사": "임신과 분만, 산후관리, 신생아 간호를 돕습니다.",
    "약사": "의약품 조제, 약력관리, 복약지도 업무를 수행합니다.",
    "한약사": "한약과 한약제제에 관한 약사 업무를 담당합니다.",
    "임상병리사": "혈액과 체액, 세포, 조직 등의 검체를 채취하고 검사합니다.",
    "방사선사": "방사선 장비 등을 취급, 관리해 진단정보 제공 및 치료 업무를 수행합니다.",
    "물리치료사": "운동, 열, 전기, 광선 등을 활용해 신체기능장애와 통증의 완화 및 회복을 돕습니다.",
    "작업치료사": "환자의 신체적 장애와 정신적, 정서적 어려움에 맞는 작업훈련 등 치료 활동을 수행합니다.",
    "치과기공사": "치과의사의 의뢰에 따라 치과기공물과 충전물 등을 제작, 가공, 수리합니다.",
    "치과위생사": "치과의사를 보조하고 치주질환 예방과 구강관리 안내 업무를 수행합니다.",
    "보건의료정보관리사": "의료 및 보건지도 기록과 정보를 분류, 확인, 유지, 관리합니다.",
    "안경사": "안경을 조제, 판매하고 콘택트렌즈를 판매하며 시력 보조구의 사용을 안내합니다.",
    "영양사": "식단을 계획하고 급식관리와 영양교육 및 상담 업무를 수행합니다.",
    "위생사": "감염과 중독 등 위해요인을 예방하기 위한 위생업무를 수행합니다.",
    "응급구조사": "응급환자를 상담, 구조, 이송하고 응급처치를 수행합니다.",
    "의지·보조기기사": "신체 기능을 돕기 위한 의학과 공학 기반 재활서비스에 종사합니다.",
    "언어재활사": "의사소통에 어려움이 있는 사람의 중재와 재활을 담당합니다.",
    "보건교육사": "건강한 행동을 돕는 보건교육과 질병 예방 및 건강증진 업무를 수행합니다.",
    "요양보호사": "일상생활이 어려운 성인의 신체활동과 일상생활을 지원합니다.",
    "간호조무사": "의사나 간호사의 지시 아래 환자 간호와 진료 보조 업무를 수행합니다.",
    "장애인재활상담사": "장애인의 재활상담, 사례관리, 직업재활 등을 지원합니다.",
    "보조공학사": "장애인과 노인을 위한 보조공학기기를 개발, 관리, 수리하고 개인에 맞게 제작합니다.",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalized(name: str) -> str:
    return re.sub(r"\s+", "", name)


def current_targets() -> dict[str, dict]:
    with closing(sqlite3.connect(DB)) as connection:
        rows = connection.execute("""SELECT q.id,q.name,q.source_id
            FROM qualification q LEFT JOIN qnet_catalog_map m ON m.qualification_id=q.id
            WHERE q.family='national_professional'
              AND NULLIF(TRIM(q.overview),'') IS NULL AND m.qualification_id IS NULL""")
        result = {}
        for identifier, name, source_id in rows:
            key = normalized(name)
            if key in result:
                raise ValueError(f"Ambiguous catalog name: {name}")
            result[key] = {"id": identifier, "name": name, "source_id": source_id}
        return result


def official_links(nav: bytes, targets: dict[str, dict]) -> list[dict]:
    soup = BeautifulSoup(nav, "html.parser")
    found = []
    seen = set()
    for anchor in soup.find_all("a", href=LINK_RE):
        label = anchor.get_text(" ", strip=True)
        record = targets.get(normalized(label))
        if record is None:
            continue
        if record["id"] in seen:
            raise ValueError(f"Duplicate Kuksiwon profession link: {record['id']}")
        seen.add(record["id"])
        found.append({**record, "official_list_name": label,
                      "url": urljoin(BASE, anchor["href"])})
    return found


def fetch(row: dict) -> tuple[dict, bytes]:
    response = requests.get(row["url"], timeout=30, headers={"User-Agent": "Qualifications-catalog/1.0"})
    response.raise_for_status()
    if response.url != row["url"]:
        raise ValueError(f"Unexpected redirect: {response.url}")
    return row, response.content


def extract(row: dict, content: bytes) -> dict:
    soup = BeautifulSoup(content, "html.parser")
    top = soup.select_one(".job-top")
    overview = ""
    if top is not None:
        for box in top.select(".box"):
            strong = box.find("strong")
            if strong and strong.get_text(" ", strip=True) == "개요":
                listing = box.select_one("ul.ul-list1")
                if listing:
                    direct = listing.find_all("li", recursive=False)
                    overview = " ".join(item.get_text(" ", strip=True) for item in direct
                                        if not item.get_text(" ", strip=True).startswith("(출처"))
                break
    overview = re.sub(r"\s+", " ", overview).strip()
    exact_name = normalized(row["name"])
    mention = exact_name in normalized(overview)
    if not overview:
        finding = "no_overview"
    elif len(overview) > 600:
        finding = "long_overview_review_needed"
    elif row["name"] not in REVIEWED_SUMMARIES:
        finding = "summary_review_needed"
    else:
        finding = "reviewed_official_overview"
    return {**row, "raw_path": str((RAW / (row["id"].removeprefix("NP:") + ".html")).relative_to(ROOT)).replace("\\", "/"),
            "sha256": digest(content), "raw_overview": overview,
            "overview_names_qualification": mention,
            "overview": REVIEWED_SUMMARIES.get(row["name"]) if finding == "reviewed_official_overview" else None,
            "finding": finding}


def collect() -> dict:
    targets = current_targets()
    RAW.mkdir(parents=True, exist_ok=True)
    response = requests.get(LIST_URL, timeout=30, headers={"User-Agent": "Qualifications-catalog/1.0"})
    response.raise_for_status()
    if response.url != LIST_URL:
        raise ValueError(f"Unexpected official list redirect: {response.url}")
    NAV.write_bytes(response.content)
    links = official_links(response.content, targets)
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(fetch, links))
    rows = []
    for row, content in fetched:
        path = RAW / (row["id"].removeprefix("NP:") + ".html")
        path.write_bytes(content)
        rows.append(extract(row, content))
    report = {"checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
              "official_list_url": LIST_URL, "official_list_raw": str(NAV.relative_to(ROOT)).replace("\\", "/"),
              "official_list_sha256": digest(response.content), "catalog_blank_non_qnet": len(targets),
              "exact_name_links": len(links), "rows": rows, "applied": False}
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def review_cached() -> dict:
    report = json.loads(AUDIT.read_text(encoding="utf-8"))
    if digest(NAV.read_bytes()) != report["official_list_sha256"]:
        raise ValueError("Official profession list changed since audit")
    revised = []
    for row in report["rows"]:
        content = (ROOT / row["raw_path"]).read_bytes()
        if digest(content) != row["sha256"]:
            raise ValueError(f"Official HTML changed: {row['id']}")
        revised.append(extract(row, content))
    report["rows"] = revised
    report["reviewed_at_kst"] = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def apply() -> dict:
    report = json.loads(AUDIT.read_text(encoding="utf-8"))
    if digest(NAV.read_bytes()) != report["official_list_sha256"]:
        raise ValueError("Official profession list changed since audit")
    evidence = [row for row in report["rows"] if row["finding"] == "reviewed_official_overview"]
    with closing(sqlite3.connect(DB, timeout=60)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for row in evidence:
            content = (ROOT / row["raw_path"]).read_bytes()
            if digest(content) != row["sha256"]:
                raise ValueError(f"Official HTML changed: {row['id']}")
            if extract(row, content)["overview"] != row["overview"]:
                raise ValueError(f"Overview parse changed: {row['id']}")
            current = connection.execute("SELECT name,source_id,overview FROM qualification WHERE id=?",
                                         (row["id"],)).fetchone()
            if current != (row["name"], row["source_id"], None):
                raise ValueError(f"Catalog identity or blank overview changed: {row['id']}")
        with connection:
            for row in evidence:
                updated = connection.execute("""UPDATE qualification SET overview=?
                    WHERE id=? AND name=? AND source_id=? AND NULLIF(TRIM(overview),'') IS NULL""",
                    (row["overview"], row["id"], row["name"], row["source_id"]))
                if updated.rowcount != 1:
                    raise ValueError(f"Catalog identity changed during application: {row['id']}")
            if connection.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Broken foreign key after Kuksiwon overview import")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Database integrity check failed")
    report["applied"] = True
    report["applied_count"] = len(evidence)
    report["applied_at_kst"] = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--review-cache", action="store_true")
    args = parser.parse_args()
    if args.apply and args.review_cache:
        parser.error("Select one operation")
    result = apply() if args.apply else review_cached() if args.review_cache else collect()
    print(json.dumps({key: result.get(key) for key in
                      ("catalog_blank_non_qnet", "exact_name_links", "applied_count")},
                     ensure_ascii=False))
