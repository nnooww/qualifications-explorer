"""Audit exact Q-Net professional basic-info overviews and optionally import them.

    python fill_qnet_professional_overviews_20261201.py --collect
    python fill_qnet_professional_overviews_20261201.py
    python fill_qnet_professional_overviews_20261201.py --apply

The collector stores the original public HTML. The audit accepts an overview
only if the Q-Net qualification code, exact qualification name, professional
group, and inner overview title agree. No schedule or unrelated field is
changed. The apply step refuses any database or source drift.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "qnet_professional_overviews_20261201"
NAV = RAW / "navigation.html"
AUDIT = ROOT / "audit_qnet_professional_overviews_20261201.json"
BASE = "https://www.q-net.or.kr/crf005.do"
ISSUER = "한국산업인력공단"
SPACE = re.compile(r"\s+")

# Each short factual summary is checked against the pinned Q-Net overview for
# that exact code. This avoids reproducing obsolete ministry names, historic
# legal citations, and editorial typos found in several official paragraphs.
SUMMARY_BY_GROUP = {
    "가맹거래사": "가맹사업의 거래질서와 정보공개서, 가맹계약서, 분쟁조정 관련 업무를 다룹니다.",
    "감정사": "선박과 화물의 상태, 손상 및 손해 등을 조사하고 감정보고서를 작성합니다.",
    "감정평가사": "부동산과 동산 등 유무형 재산의 경제적 가치를 평가하여 금액으로 표시합니다.",
    "검량사": "선적화물의 용적과 중량을 중립적 입장에서 산정하고 증명합니다.",
    "검수사": "수출입 화물의 수량과 상태를 확인하고 인도 과정을 증명합니다.",
    "공인노무사": "노동관계 법령 및 노무관리 분야의 자문과 관련 업무를 수행합니다.",
    "공인중개사": "부동산 거래의 중개 업무를 수행합니다.",
    "관세사": "화주로부터 위탁받아 수출입 신고와 통관 관련 업무를 대리합니다.",
    "국내여행안내사": "국내여행안내사 자격시험을 통해 취득하는 관광 분야 국가자격입니다.",
    "농산물품질관리사": "농산물의 원산지 표시 신뢰성과 유통 질서 향상을 위해 도입된 자격입니다.",
    "물류관리사": "물류시설의 합리적 운영과 관리, 물류체계 개선을 위한 전문자격입니다.",
    "변리사": "발명자와 출원인의 권리 보호 및 산업재산권 분쟁 관련 업무를 담당합니다.",
    "세무사": "납세자를 대리하여 조세 신고와 세무 서류 작성, 상담 및 자문을 수행합니다.",
    "소방시설관리사": "소방시설을 점검하고 유지, 관리하는 전문인력을 위한 자격입니다.",
    "소방안전교육사": "영유아와 학생 등을 대상으로 화재 예방과 대응 교육을 수행합니다.",
    "손해평가사": "농업재해보험의 보험금 지급 사유에 따른 피해와 손해액을 확인, 평가합니다.",
    "수산물품질관리사": "수산물의 품질관리와 상품성 향상, 공정한 거래를 위한 자격입니다.",
    "호텔경영사": "관광호텔업의 총괄 관리와 경영 업무를 담당합니다.",
    "호텔관리사": "관광호텔의 객실 관리와 가족호텔업의 경영 업무를 담당합니다.",
    "호텔서비스사": "호텔에서 외국어와 서비스 지식을 바탕으로 고객 서비스를 제공합니다.",
    "경비지도사": "경비원을 지도, 감독 및 교육하는 자격입니다.",
    "관광통역안내사": "외국인 관광객의 국내 여행 안내와 한국 문화 소개 업무를 수행합니다.",
    "박물관 및 미술관 준학예사": "박물관과 미술관에서 전시 기획, 작품 수집 및 관리 업무를 담당할 학예 인력을 위한 자격입니다.",
    "경매사": "도매시장 등에서 상장 농수산물의 가격평가와 경락자 결정 업무를 담당합니다.",
    "경영지도사": "중소기업의 경영 문제를 진단하고 인사, 재무, 생산, 판매 등 경영 분야를 지도, 자문합니다.",
    "산업안전지도사": "사업장의 안전 문제를 진단하고 개선 방안과 생산공정 관련 안전대책을 지도, 자문합니다.",
    "산업보건지도사": "사업장의 위생 및 보건 문제를 진단하고 생산공정 관련 보건대책을 지도, 자문합니다.",
    "행정사": "위임을 받아 행정기관 제출 서류의 작성과 제출, 신청 및 신고 등의 업무를 대리합니다.",
    "기술지도사": "중소기업의 기술 문제를 진단하고 공정개선, 자동화 및 신기술 개발 등을 지도, 자문합니다.",
    "사회복지사1급": "전문 지식과 기술을 바탕으로 보호가 필요한 사람들에게 복지 서비스를 제공합니다.",
    "정수시설운영관리사": "정수시설의 운영과 관리 업무를 수행하는 자격입니다.",
    "주택관리사보": "공동주택의 운영, 유지, 보수와 공용시설의 안전관리를 담당합니다.",
    "청소년지도사": "청소년의 수련, 문화, 교류 활동을 지도하는 자격입니다.",
    "청소년상담사": "청소년 상담 관련 자격시험과 연수를 거쳐 청소년 상담 업무를 수행합니다.",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean(value: str) -> str:
    return SPACE.sub(" ", value.replace("\xa0", " ")).strip()


def targets() -> list[dict]:
    with sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=15) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT q.id, q.name, q.managing_body, m.qnet_code, m.qnet_name,
                   m.qnet_qualgbcd
              FROM qualification q
              JOIN qnet_catalog_map m ON m.qualification_id=q.id
             WHERE q.family='national_professional'
               AND COALESCE(TRIM(q.overview),'')=''
             ORDER BY q.id
        """).fetchall()
    result = [dict(row) for row in rows]
    codes = [row["qnet_code"] for row in result]
    if len(codes) != len(set(codes)):
        raise ValueError("Q-Net codes are not unique")
    for row in result:
        if row["name"] != row["qnet_name"] or row["qnet_qualgbcd"] != "S":
            raise ValueError(f"Q-Net professional identity mismatch: {row}")
        if row["managing_body"] not in (None, ISSUER):
            raise ValueError(f"Q-Net issuer mismatch: {row}")
    return result


def navigation() -> tuple[dict[str, str], str]:
    content = NAV.read_bytes()
    soup = BeautifulSoup(content, "html.parser")
    groups: dict[str, str] = {}
    for anchor in soup.select("a[href]"):
        href = anchor["href"]
        match = re.search(r"/man001\.do\?[^\"']*\bgId=(\d+)[^\"']*\bgSite=L", href)
        if not match:
            continue
        name = clean(anchor.get_text(" ", strip=True))
        if name in groups and groups[name] != match.group(1):
            raise ValueError(f"Ambiguous Q-Net group ID for {name}")
        groups[name] = match.group(1)
    if len(groups) != 37 or groups.get("감정평가사") != "60":
        raise ValueError(f"Unexpected Q-Net professional navigation: {len(groups)} groups")
    return groups, digest(content)


def group_for(name: str, groups: dict[str, str]) -> tuple[str, str]:
    compact = name.replace(" ", "")
    matches = []
    for group, gid in groups.items():
        stem = group.replace(" ", "")
        if compact == stem or compact.startswith(stem + "("):
            matches.append((group, gid))
        elif (stem in {"청소년상담사", "청소년지도사", "경비지도사", "행정사"}
              and compact.endswith(stem)):
            matches.append((group, gid))
        elif stem == "정수시설운영관리사" and re.fullmatch(stem + r"[123]급", compact):
            matches.append((group, gid))
    if len(matches) != 1:
        raise ValueError(f"Cannot uniquely map Q-Net group for {name}: {matches}")
    return matches[0]


def source_url(code: str, gid: str) -> str:
    return BASE + "?" + urlencode({
        "id": "crf00503s01", "gSite": "L", "gId": gid,
        "jmCd": code, "jmInfoDivCcd": "A0",
    })


def raw_path(code: str) -> Path:
    return RAW / f"{code}.html"


def collect_one(row: dict, groups: dict[str, str]) -> tuple[str, int]:
    path = raw_path(row["qnet_code"])
    if path.exists():
        return row["id"], path.stat().st_size
    group, gid = group_for(row["name"], groups)
    url = source_url(row["qnet_code"], gid)
    last_error = None
    for _ in range(2):
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            if "text/html" not in response.headers.get("content-type", ""):
                raise ValueError(f"Not HTML: {url}")
            path.write_bytes(response.content)
            return row["id"], len(response.content)
        except (requests.RequestException, ValueError) as error:
            last_error = error
    raise RuntimeError(f"Q-Net request failed: {row['id']} {group} {url}: {last_error}")


def extract(row: dict, groups: dict[str, str]) -> dict:
    group, gid = group_for(row["name"], groups)
    path = raw_path(row["qnet_code"])
    content = path.read_bytes()
    soup = BeautifulSoup(content, "html.parser")
    titles = []
    for textarea in soup.select("textarea[id^=contents_text_]"):
        title = textarea.select_one("title")
        body = textarea.select_one("body")
        if title and body:
            titles.append((clean(title.get_text(" ", strip=True)),
                           clean(body.get_text(" ", strip=True))))
    expected = row["name"] + " 개요"
    exact = [body for title, body in titles if title == expected]
    if len(exact) > 1:
        raise ValueError(f"Duplicate exact Q-Net overview for {row['id']}")
    source_overview = exact[0] if exact else None
    if source_overview and source_overview in {"내용없음", "해당없음", "-"}:
        source_overview = None
    if source_overview and (len(source_overview) < 15 or len(source_overview) > 5000):
        raise ValueError(f"Suspicious Q-Net overview length for {row['id']}: {len(source_overview)}")
    if source_overview and group not in SUMMARY_BY_GROUP:
        raise ValueError(f"No reviewed short summary for {group}")
    overview = SUMMARY_BY_GROUP[group] if source_overview else None
    return {
        "id": row["id"], "name": row["name"], "qnet_code": row["qnet_code"],
        "qnet_group": group, "group_id": gid,
        "catalog_managing_body": row["managing_body"],
        "source_url": source_url(row["qnet_code"], gid),
        "source_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": digest(content),
        "overview_title": expected if exact else None,
        "source_overview": source_overview,
        "overview": overview,
        "other_section_titles": [title for title, _ in titles if title != expected],
        "finding": "exact_overview" if overview else "no_exact_overview",
    }


def stage() -> dict:
    groups, nav_sha = navigation()
    rows = targets()
    staged = [extract(row, groups) for row in rows]
    return {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "blank-overview national-professional qualifications with exact Q-Net code",
        "official_navigation_url": BASE + "?id=crf00503&jmCd=9745",
        "official_navigation_raw_path": str(NAV.relative_to(ROOT)).replace("\\", "/"),
        "official_navigation_sha256": nav_sha,
        "counts": dict(Counter(row["finding"] for row in staged)),
        "rows": staged,
        "applied": False,
    }


def apply(report: dict) -> int:
    previous = json.loads(AUDIT.read_text(encoding="utf-8"))
    for key in ("official_navigation_sha256", "counts", "rows"):
        if report[key] != previous[key]:
            raise ValueError(f"Audited Q-Net source or DB target drift: {key}")
    fills = [row for row in report["rows"] if row["overview"]]
    with sqlite3.connect(DB, timeout=30) as db:
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("BEGIN IMMEDIATE")
        for row in fills:
            exact = db.execute("""
                SELECT q.id, q.name, q.family, q.managing_body, q.overview,
                       m.qnet_code, m.qnet_name, m.qnet_qualgbcd
                  FROM qualification q JOIN qnet_catalog_map m
                    ON m.qualification_id=q.id WHERE q.id=?
            """, (row["id"],)).fetchone()
            if exact != (row["id"], row["name"], "national_professional",
                         row["catalog_managing_body"], None, row["qnet_code"],
                         row["name"], "S"):
                raise ValueError(f"Database target changed: {row['id']} {exact}")
            db.execute("UPDATE qualification SET overview=? WHERE id=?",
                       (row["overview"], row["id"]))
        db.commit()
    return len(fills)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.collect and args.apply:
        parser.error("collect and apply are separate stages")
    RAW.mkdir(parents=True, exist_ok=True)
    if args.collect:
        if not NAV.exists():
            response = requests.get(BASE, params={"id": "crf00503", "jmCd": "9745"}, timeout=30)
            response.raise_for_status()
            NAV.write_bytes(response.content)
        groups, _ = navigation()
        rows = targets()
        for row in rows:
            group_for(row["name"], groups)
        with ThreadPoolExecutor(max_workers=4) as pool:
            lengths = list(pool.map(lambda row: collect_one(row, groups), rows))
        print(json.dumps({"collected": len(lengths), "bytes": sum(size for _, size in lengths)}, ensure_ascii=False))
        return
    report = stage()
    if args.apply:
        count = apply(report)
        report["applied"] = True
        report["applied_count"] = count
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"checked": len(report["rows"]), "counts": report["counts"],
                      "applied": report["applied"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
