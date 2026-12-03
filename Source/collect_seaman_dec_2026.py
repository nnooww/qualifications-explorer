"""Save the issuer's annual sea-officer table and three round-detail popups."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "raw" / "seaman_2026_dec_rounds.json"
BASE = "https://lems.seaman.or.kr"
CALENDAR_URL = BASE + "/Lems/LAExamSchedule/selectLAExamScheduleView.do"
POPUP_URL = BASE + "/Lems/LAExamSchedule/selectLAExamSchedulePop.do"


def main() -> None:
    with requests.Session() as session:
        main_response = session.get(CALENDAR_URL, timeout=30)
        main_response.raise_for_status()
        popups = {}
        for number in (22, 23, 24):
            params = {"examGroup": "1", "examYear": "2026", "examDvn": "3", "examNo": str(number)}
            response = session.post(POPUP_URL, data=params, timeout=30)
            response.raise_for_status()
            popups[str(number)] = {"url": POPUP_URL, "post_data": params, "html": response.text}
    snapshot = {
        "collected_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "calendar_url": CALENDAR_URL,
        "calendar_html": main_response.text,
        "popups": popups,
    }
    OUT.write_text(json.dumps(snapshot, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"path": str(OUT.relative_to(ROOT)).replace("\\", "/"),
                      "sha256": hashlib.sha256(OUT.read_bytes()).hexdigest(),
                      "bytes": OUT.stat().st_size}, ensure_ascii=False))


if __name__ == "__main__":
    main()
