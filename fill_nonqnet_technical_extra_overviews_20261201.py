"""Add seven exact non-Q-Net technical descriptions from official issuer pages."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "nonqnet_technical_overviews_20261201"
AUDIT = ROOT / "audit_nonqnet_technical_extra_overviews_20261201.json"
KST = timezone(timedelta(hours=9))

SOURCES = (
    ("서비스·경험디자인기사", "kidp_service.html", "https://kidp.or.kr/?menuno=1377",
     "사용자 중심 디자인 과정을 통해 서비스와 경험의 콘셉트, 모델을 개발하고 운영합니다.",
     "서비스·경험디자인 콘셉트와 모델을 개발하고 운영하는 직무"),
    ("게임기획전문가", "kgq_plan.html", "https://www.kgq.or.kr/service/info/cert1.do",
     "게임 시나리오와 이벤트 연출, 시스템 설계 등 게임 기획 업무를 수행합니다.",
     "게임 시나리오, 게임 이벤트 연출, 게임 시스템 설계"),
    ("게임그래픽전문가", "kgq_graphics.html", "https://www.kgq.or.kr/service/info/cert2.do",
     "게임 화면의 드로잉, 원화, 컴퓨터 그래픽과 동영상 제작 업무를 수행합니다.",
     "게임 화면의 그래픽에 관한 드로잉, 원화작업 및 컴퓨터 그래픽, 동영상 제작"),
    ("게임프로그래밍전문가", "kgq_programming.html", "https://www.kgq.or.kr/service/info/cert3.do",
     "게임 동작을 구현하는 프로그래밍 업무를 수행합니다.",
     "게임 동작을 구현하는 프로그래밍 작성 직무수행"),
    ("영사기능사", "enap_movie.html",
     "https://www.enap.or.kr/front/content/contentViewer.do?contentId=CONTENT_0000011",
     "영화 상영시스템을 이해하고 영사 장비를 운용하는 실무 능력을 평가합니다.",
     "영화상영시스템 전반에 대한 이해는 물론 운용과 관련된 다양한 실무능력"),
    ("영사산업기사", "enap_movie_industrial.html",
     "https://www.enap.or.kr/front/content/contentViewer.do?contentId=CONTENT_0000001",
     "상영장비를 운용하고 유지관리하며 극장 영사시스템 전반을 다루는 능력을 평가합니다.",
     "상영장비의 운용 및 유지관리 역량"),
    ("빅데이터분석기사", "qnet_bigdata.html",
     "https://www.q-net.or.kr/crf005.do?id=crf00503s01&jmCd=1324&jmInfoDivCcd=B0",
     "빅데이터 분석의 기획, 탐색, 모델링, 결과 해석과 실무 능력을 평가합니다.",
     "빅데이터 분석 기획"),
)


def collect() -> dict:
    rows = []
    with sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True) as connection:
        for name, filename, url, overview, evidence in SOURCES:
            path = RAW / filename
            raw = path.read_bytes()
            soup = BeautifulSoup(raw, "html.parser")
            text = soup.get_text(" ", strip=True)
            if name not in text or evidence not in text:
                raise ValueError(f"Official page identity or evidence missing: {name}")
            if name == "빅데이터분석기사" and not all(
                    value in text for value in ("빅데이터 탐색", "빅데이터 모델링", "빅데이터 결과해석", "빅데이터 분석 실무")):
                raise ValueError("Q-Net big-data exam fields are incomplete")
            if "·" in overview:
                raise ValueError(f"Overview punctuation requires normalization: {name}")
            matches = connection.execute(
                "SELECT q.id FROM qualification q "
                "LEFT JOIN qnet_catalog_map m ON m.qualification_id=q.id "
                "WHERE q.name=? AND q.family='national_technical' "
                "AND q.source_id='national-technical-law-2026' "
                "AND NULLIF(TRIM(q.overview),'') IS NULL AND m.qualification_id IS NULL",
                (name,),
            ).fetchall()
            if len(matches) != 1:
                raise ValueError(f"One exact blank qualification not found: {name}")
            rows.append({
                "id": matches[0][0], "name": name, "overview": overview,
                "source_url": url, "source_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "source_sha256": hashlib.sha256(raw).hexdigest(),
                "source_excerpt": text[text.index(evidence):text.index(evidence) + len(evidence)],
            })
    return {"checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "scope": "Seven official issuer or Q-Net descriptions for exact non-Q-Net technical rows",
            "staged_count": len(rows), "applied": False, "rows": rows}


def apply(stage: dict) -> int:
    with sqlite3.connect(DB, timeout=60) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        with connection:
            for row in stage["rows"]:
                if hashlib.sha256((ROOT / row["source_raw_path"]).read_bytes()).hexdigest() != row["source_sha256"]:
                    raise ValueError(f"Official page hash differs: {row['name']}")
                update = connection.execute(
                    "UPDATE qualification SET overview=? WHERE id=? AND name=? "
                    "AND family='national_technical' AND source_id='national-technical-law-2026' "
                    "AND NULLIF(TRIM(overview),'') IS NULL",
                    (row["overview"], row["id"], row["name"]),
                )
                if update.rowcount != 1:
                    raise ValueError(f"Catalog changed before apply: {row['name']}")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Catalog integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Broken foreign keys")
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
