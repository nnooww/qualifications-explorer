"""Add official introductions for featured national professional entries.

This is an evidence-backed, repeatable catalog patch. It never supplies an
unpublished registration or result date and never turns a no-grade credential
into a made-up grade. The default run only reports proposed changes. Use
--apply --database PATH to update a reviewed copy, then the production catalog.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
REVIEWED_ON = "2026-12-03"
TS = "https://main.kotsa.or.kr/portal/contents.do?menuCode=02010200"
OFFICER = "https://lems.seaman.or.kr/Lems/Officer/selectOfficerView.do"
ENGINEER = "https://lems.seaman.or.kr/Lems/Engineer/selectEngineerView.do"
KCG = "https://boat.kcg.go.kr/home/lcnsExpr/lcnsExprGdnc/infoView19.do"
SOCIAL_WELFARE_LAW = "https://www.law.go.kr/법령/사회복지사업법/제11조"
CPA_LAW = "https://www.law.go.kr/법령/공인회계사법/제5조"
KCCI_DISTRIBUTION = "https://license.korcham.net/co/examguide.do?cd=0201&mm=31"
ANIMAL_HEALTH = "https://vt-exam.or.kr/"


@dataclass(frozen=True)
class Introduction:
    name: str
    overview: str
    source_title: str
    source_url: str
    display_group: str | None = None


INTRODUCTIONS = {
    "NP:사회복지사": Introduction(
        "사회복지사",
        "사회복지에 관한 전문지식과 기술을 갖춘 사람에게 발급하는 국가자격입니다. "
        "1급과 2급으로 구분되며, 1급 자격은 국가시험에 합격한 사람에게 부여합니다.",
        "사회복지사업법 제11조 사회복지사 자격증의 발급", SOCIAL_WELFARE_LAW,
    ),
    "NP:공인회계사": Introduction(
        "공인회계사",
        "회계에 관한 감사, 감정, 증명 등의 직무를 수행하는 국가전문자격입니다. "
        "금융위원회가 실시하는 공인회계사시험은 제1차시험과 제2차시험으로 이루어집니다.",
        "공인회계사법 제5조 공인회계사시험", CPA_LAW,
    ),
    "NP:유통관리사": Introduction(
        "유통관리사",
        "유통 현장에서 소비자 동향 파악과 판매 관리 등에 필요한 능력을 평가하는 국가자격입니다. "
        "대한상공회의소가 시험을 시행하며 1급, 2급, 3급으로 구분됩니다.",
        "대한상공회의소 자격평가사업단 유통관리사 종목소개", KCCI_DISTRIBUTION,
    ),
    "NP:동물보건사": Introduction(
        "동물보건사",
        "농림축산식품부장관의 자격인정을 받은 사람으로, 동물병원에서 수의사의 지도 아래 "
        "동물의 간호 또는 진료 보조 업무를 수행할 수 있습니다. 자격시험에서는 기초, 예방, 임상 동물보건학과 관련 법규를 평가합니다.",
        "동물보건사 자격시험 공식 안내", ANIMAL_HEALTH,
    ),
    "NP:경량항공기조종사": Introduction(
        "경량항공기조종사",
        "경량항공기를 안전하게 조종할 수 있는지 검증하는 자격증명입니다. "
        "항공안전법 제109조에 근거하며 한국교통안전공단에서 자격시험을 시행합니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
    ),
    "NP:기관사": Introduction(
        "기관사",
        "선박의 기관 운전과 관리 업무에 필요한 해기사 면허입니다. "
        "한국해양수산연수원이 시험을 시행하며 기관, 직무일반, 영어 등 시험과목은 면허 등급에 따라 달라집니다.",
        "한국해양수산연수원 기관사 면허 및 시험과목", ENGINEER,
    ),
    "NP:동력수상레저기구조종면허": Introduction(
        "동력수상레저기구조종면허",
        "동력수상레저기구를 조종하기 위한 면허로, 일반조종 1급과 2급, 요트조종으로 구분됩니다. "
        "면허 종류에 따라 조종할 수 있는 기구가 다르며 해양경찰청에서 필기와 실기시험을 안내합니다.",
        "해양경찰청 수상레저종합정보 조종면허의 종류", KCG,
    ),
    "NP:사업용조종사": Introduction(
        "사업용조종사",
        "항공기 운항에 필요한 조종 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단의 시험은 비행기, 헬리콥터, 비행선, 활공기 등 항공기 종류별로 시행되며 학과시험과 실기시험으로 구성됩니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
    ),
    "NP:운송용조종사": Introduction(
        "운송용조종사",
        "비행기 또는 헬리콥터 운항에 필요한 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단이 학과시험과 실기시험을 시행하며 학과시험에는 항공법규, 비행이론, 공중항법, 항공기상 등이 포함됩니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
    ),
    "NP:운항관리사": Introduction(
        "운항관리사",
        "항공기 운항관리 업무에 필요한 지식과 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단의 학과시험 과목에는 항공법규, 항공기, 항행안전시설, 항공기상, 항공통신이 포함됩니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
        display_group="항공종사자",
    ),
    "NP:자가용조종사": Introduction(
        "자가용조종사",
        "항공기 조종에 필요한 지식과 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단의 시험은 비행기, 헬리콥터, 비행선, 활공기 등 항공기 종류별로 시행되며 학과시험과 실기시험으로 구성됩니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
    ),
    "NP:항공교통관제사": Introduction(
        "항공교통관제사",
        "항공교통관제 업무에 필요한 지식과 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단의 학과시험 과목에는 항공법규, 관제일반, 항행안전시설, 항공기상, 항공교통 및 통신 정보업무가 포함됩니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
        display_group="항공종사자",
    ),
    "NP:항공정비사": Introduction(
        "항공정비사",
        "항공기 정비 업무에 필요한 지식과 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단의 시험은 비행기, 헬리콥터, 전자, 전기 및 계기 등 업무 종류에 따라 과목이 달라집니다.",
        "한국교통안전공단 항공종사자 및 경량항공기조종사 자격증명 시험", TS,
    ),
    "NP:항해사": Introduction(
        "항해사",
        "선박의 항해와 운항 업무를 수행하기 위한 해기사 면허입니다. "
        "한국해양수산연수원이 시험을 시행하며 항해, 운용 등 시험과목과 승무경력 요건은 면허 등급에 따라 달라집니다.",
        "한국해양수산연수원 항해사 면허 및 시험과목", OFFICER,
    ),
}

PREVIOUS_OVERVIEWS = {
    "NP:항공정비사": (
        "항공기 정비 업무에 필요한 지식과 능력을 검증하는 항공종사자 자격증명입니다. "
        "한국교통안전공단의 시험은 비행기, 헬리콥터, 전자·전기·계기 등 업무 종류에 따라 과목이 달라집니다."
    ),
}


def validate_source_data() -> None:
    if len(INTRODUCTIONS) != 14:
        raise ValueError("Expected exactly fourteen professional introductions")
    for identifier, item in INTRODUCTIONS.items():
        if identifier != f"NP:{item.name}" or len(item.overview.strip()) < 35:
            raise ValueError(f"Invalid qualification or overview: {identifier}")
        parsed = urlparse(item.source_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError(f"Expected an official HTTPS source: {identifier}")


def review(connection: sqlite3.Connection) -> list[dict]:
    proposed = []
    for identifier, item in INTRODUCTIONS.items():
        row = connection.execute(
            "SELECT name, family, grade, overview FROM qualification WHERE id=?", (identifier,)
        ).fetchone()
        if row is None or (row[0], row[1]) != (item.name, "national_professional"):
            raise ValueError(f"Qualification identity changed: {identifier}")
        if item.display_group and row[2] != "없음":
            raise ValueError(f"The no-grade source changed; review its display group: {identifier}")
        existing = (row[3] or "").strip()
        if existing and existing not in {item.overview, PREVIOUS_OVERVIEWS.get(identifier)}:
            raise ValueError(f"Conflicting existing overview; review manually: {identifier}")
        if existing and existing == PREVIOUS_OVERVIEWS.get(identifier):
            evidence = connection.execute(
                "SELECT source_url, overview_sha256 FROM qualification_overview_evidence "
                "WHERE qualification_id=?", (identifier,)
            ).fetchone()
            prior_digest = hashlib.sha256(existing.encode("utf-8")).hexdigest()
            if evidence != (item.source_url, prior_digest):
                raise ValueError(f"Earlier overview provenance does not match: {identifier}")
        proposed.append({
            "id": identifier,
            "name": item.name,
            "action": "already_present" if existing == item.overview else "refresh_overview" if existing else "add_overview",
            "display_group": item.display_group,
            "source_url": item.source_url,
        })
    return proposed


def apply(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS qualification_overview_evidence (
            qualification_id TEXT PRIMARY KEY REFERENCES qualification(id),
            source_title TEXT NOT NULL,
            source_url TEXT NOT NULL,
            reviewed_on TEXT NOT NULL,
            overview_sha256 TEXT NOT NULL,
            display_group TEXT
        )
    """)
    for identifier, item in INTRODUCTIONS.items():
        connection.execute(
            "UPDATE qualification SET overview=? WHERE id=? "
            "AND (overview IS NULL OR trim(overview)='' OR overview=?)",
            (item.overview, identifier, PREVIOUS_OVERVIEWS.get(identifier)),
        )
        connection.execute("""
            INSERT INTO qualification_overview_evidence
                (qualification_id,source_title,source_url,reviewed_on,overview_sha256,display_group)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(qualification_id) DO UPDATE SET
                source_title=excluded.source_title,
                source_url=excluded.source_url,
                reviewed_on=excluded.reviewed_on,
                overview_sha256=excluded.overview_sha256,
                display_group=excluded.display_group
        """, (
            identifier, item.source_title, item.source_url, REVIEWED_ON,
            hashlib.sha256(item.overview.encode("utf-8")).hexdigest(), item.display_group,
        ))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    validate_source_data()
    database = args.database.resolve(strict=True)
    if not database.is_file():
        raise ValueError(f"Catalog path is not a file: {database}")
    target = str(database) if args.apply else f"file:{database.as_posix()}?mode=ro"
    with closing(sqlite3.connect(target, timeout=30, uri=not args.apply)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        if args.apply:
            connection.execute("BEGIN IMMEDIATE")
        proposed = review(connection)
        if args.apply:
            try:
                apply(connection)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    print(json.dumps({"applied": args.apply, "database": str(database),
                      "items": proposed}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
