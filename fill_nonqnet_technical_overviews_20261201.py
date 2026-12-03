"""Fill blank non-Q-Net national technical overviews from exact official issuer pages.

The cached HTML is reviewed before --apply.  Only listed qualification names are
eligible; the source excerpt and SHA-256 remain in the audit file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "nonqnet_technical_overviews_20261201"
AUDIT = ROOT / "audit_nonqnet_technical_overviews_20261201.json"
KST = timezone(timedelta(hours=9))

# Page codes and short descriptions were checked against each issuer's own
# qualification page.  Multiple grades share a page only when its exam table
# explicitly lists those grades.
KORCHAM = {
    "0101": (
        ("전자상거래관리사1급", "전자상거래관리사2급"),
        "인터넷 비즈니스의 경영, 기술, 마케팅 능력을 평가합니다.",
        "<전자상거래관리사> 자격시험은",
    ),
    "0102": (("워드프로세서",),
              "컴퓨터 사용과 문서 작성, 워드프로세서 편집 능력을 평가합니다.",
              "<워드프로세서> 검정은"),
    "0103": (("컴퓨터활용능력1급", "컴퓨터활용능력2급"),
              "스프레드시트와 데이터베이스 활용 능력을 평가합니다.",
              "<컴퓨터활용능력> 검정은"),
    "0104": (("전산회계운용사1급", "전산회계운용사2급", "전산회계운용사3급"),
              "회계시스템을 이용한 회계정보 운용 능력을 평가합니다.",
              "<전산회계운용사>는"),
    "0105": (("전자상거래운용사",),
              "전자상거래관리사의 업무 보조와 관련 분야의 실무 능력을 평가합니다.",
              "전자상거래관리사의 업무를 보조"),
    "0106": (("한글속기1급", "한글속기2급", "한글속기3급"),
              "발언 내용을 신속하고 정확하게 입력하고 기록하는 능력을 평가합니다.",
              "<속기> 검정은"),
    "0107": (("비서1급", "비서2급", "비서3급"),
              "경영진을 보좌하는 데 필요한 실무 능력을 평가합니다.",
              "<비서>는"),
    "0108": (("경영정보시각화능력",),
              "기업 내외부 정보를 시각화해 경영 의사결정에 필요한 내용을 표현하고 전달하는 능력을 평가합니다.",
              "<경영정보시각화능력"),
}

KCA = {
    2: "정보통신기술사", 3: "정보통신기사", 4: "정보통신산업기사",
    21: "정보통신기능사", 5: "무선설비기사", 6: "무선설비산업기사",
    7: "무선설비기능사", 8: "방송통신기사", 9: "방송통신산업기사",
    10: "방송통신기능사", 11: "전파전자통신기사",
    12: "전파전자통신산업기사", 13: "전파전자통신기능사",
    17: "통신설비기능장", 19: "정보보안산업기사", 20: "정보보안기사",
}


def normalize(value: str) -> str:
    value = value.translate(str.maketrans({"·": ",", "‧": ",", "ㆍ": ","}))
    return re.sub(r"\s+", " ", value).strip()


def excerpt_and_sha(path: Path) -> tuple[BeautifulSoup, str]:
    raw = path.read_bytes()
    return BeautifulSoup(raw, "html.parser"), hashlib.sha256(raw).hexdigest()


def collect() -> dict:
    entries = []
    for code, (names, description, needle) in KORCHAM.items():
        path = RAW / f"korcham_{code}.html"
        soup, digest = excerpt_and_sha(path)
        area = soup.select_one("div.sub_content")
        if area is None:
            raise ValueError(f"Korcham content missing: {code}")
        content = area.get_text(" ", strip=True)
        if needle not in content:
            raise ValueError(f"Korcham qualification description missing: {code}")
        for name in names:
            grade = re.search(r"([123])급$", name)
            if grade and grade.group() not in content:
                raise ValueError(f"Korcham grade missing: {name}")
            entries.append({
                "name": name, "overview": description,
                "source_url": f"https://license.korcham.net/co/examguide.do?cd={code}",
                "source_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "source_sha256": digest,
                "source_excerpt": content[content.index(needle):content.index(needle) + 350],
                "provider": "대한상공회의소",
            })
    for code, name in KCA.items():
        path = RAW / f"kca_{code:03}.html"
        soup, digest = excerpt_and_sha(path)
        heading = next((h for h in soup.find_all("h3", class_="title_type_arrow")
                        if h.get_text(" ", strip=True).startswith(name + " 수험준비물")), None)
        if heading is None:
            raise ValueError(f"KCA exact qualification heading missing: {name}")
        duties = [h for h in soup.find_all("h3", class_="title_type_arrow")
                  if h.get_text(" ", strip=True) in {"수행직무", "직무수행"}]
        if len(duties) != 1 or duties[0].find_next("ul") is None:
            raise ValueError(f"KCA duty section missing: {name}")
        source_excerpt = duties[0].find_next("ul").get_text(" ", strip=True)
        if len(source_excerpt) < 25 or len(source_excerpt) > 1000:
            raise ValueError(f"KCA duty text unusual length: {name}")
        entries.append({
            "name": name, "overview": normalize(source_excerpt),
            "source_url": f"https://www.cq.or.kr/qh_quagm01_{code:03}.do",
            "source_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "source_sha256": digest, "source_excerpt": source_excerpt,
            "provider": "한국방송통신전파진흥원",
        })
    if len({row["name"] for row in entries}) != len(entries):
        raise ValueError("Duplicate qualification names")
    with sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True) as connection:
        for row in entries:
            found = connection.execute(
                "SELECT q.id,q.name,q.source_id FROM qualification q "
                "LEFT JOIN qnet_catalog_map m ON m.qualification_id=q.id "
                "WHERE q.name=? AND q.family='national_technical' "
                "AND NULLIF(TRIM(q.overview),'') IS NULL AND m.qualification_id IS NULL",
                (row["name"],),
            ).fetchall()
            if len(found) != 1 or found[0][2] != "national-technical-law-2026":
                raise ValueError(f"Exact unmatched current technical row not found: {row['name']}")
            row["id"] = found[0][0]
    return {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Blank national-technical overviews with no Q-Net code, exact official issuer pages",
        "staged_count": len(entries), "applied": False, "rows": entries,
    }


def apply(stage: dict) -> int:
    with sqlite3.connect(DB, timeout=60) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        with connection:
            for row in stage["rows"]:
                path = ROOT / row["source_raw_path"]
                if hashlib.sha256(path.read_bytes()).hexdigest() != row["source_sha256"]:
                    raise ValueError(f"Official raw page changed: {row['name']}")
                updated = connection.execute(
                    "UPDATE qualification SET overview=? WHERE id=? AND name=? "
                    "AND family='national_technical' AND source_id='national-technical-law-2026' "
                    "AND NULLIF(TRIM(overview),'') IS NULL",
                    (row["overview"], row["id"], row["name"]),
                )
                if updated.rowcount != 1:
                    raise ValueError(f"Catalog changed before apply: {row['name']}")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Catalog integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Catalog foreign key check failed")
    return len(stage["rows"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        stage = json.loads(AUDIT.read_text(encoding="utf-8"))
        count = apply(stage)
        stage["applied"] = count
        stage["applied_at_kst"] = datetime.now(KST).isoformat(timespec="seconds")
        AUDIT.write_text(json.dumps(stage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"applied": count}, ensure_ascii=False))
    else:
        stage = collect()
        AUDIT.write_text(json.dumps(stage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"staged": stage["staged_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
