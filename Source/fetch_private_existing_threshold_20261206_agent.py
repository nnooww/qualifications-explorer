"""Save current PQI detail pages used for a read-only acquisition audit."""

from __future__ import annotations

import hashlib
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "private_existing_threshold_20261206_agent"
PQI_IDS = {
    "P:2010-0402": "2209",
    "P:2009-0203": "1125",
    "P:2011-0713": "3618",
    "P:2008-0202": "337",
    "P:2008-0203": "338",
    "P:2017-004402": "47214",
}


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    for qid, number in PQI_IDS.items():
        url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={number}"
        response = session.get(url, timeout=30)
        response.raise_for_status()
        data = response.content
        soup = BeautifulSoup(data, "html.parser")
        text = soup.get_text(" ", strip=True)
        if qid[2:].split("-")[0] not in text or "자격취득현황" not in text:
            raise ValueError(f"Not a PQI detail page: {qid}")
        path = RAW / f"pqi_{qid[2:]}.html"
        path.write_bytes(data)
        print(qid, path, hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
