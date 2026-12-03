"""Archive official exam-plan PDFs used as source documents."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
SOURCE_PAGE_2026 = "https://www.moel.go.kr/info/lawinfo/instruction/view.do?bbs_seq=20251200287"
SOURCE_PAGE_2027 = "https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752"
DOCUMENTS = [
    (
        "2026_national_technical_exam_plan_full.pdf",
        "https://www.moel.go.kr/common/downloadFile.do?file_seq=20251200486&bbs_seq=20251200287&bbs_id=9&file_ext=pdf",
        SOURCE_PAGE_2026,
    ),
    (
        "2026_national_technical_exam_plan_summary.pdf",
        "https://www.moel.go.kr/common/downloadFile.do?file_seq=20251200484&bbs_seq=20251200287&bbs_id=9&file_ext=pdf",
        SOURCE_PAGE_2026,
    ),
    (
        "2027_national_technical_exam_plan_full.pdf",
        "https://www.moel.go.kr/common/downloadFile.do?file_seq=20261101476&bbs_seq=20261100752&bbs_id=9&file_ext=pdf",
        SOURCE_PAGE_2027,
    ),
    (
        "2027_national_technical_exam_plan_summary.pdf",
        "https://www.moel.go.kr/common/downloadFile.do?file_seq=20261101474&bbs_seq=20261100752&bbs_id=9&file_ext=pdf",
        SOURCE_PAGE_2027,
    ),
]


def main() -> None:
    RAW.mkdir(exist_ok=True)
    manifest = []
    for filename, url, source_page in DOCUMENTS:
        response = requests.get(url, timeout=(15, 90))
        response.raise_for_status()
        if not response.content.startswith(b"%PDF-"):
            raise ValueError(f"Not a PDF: {url}")
        target = RAW / filename
        temporary = RAW / f".{filename}.part"
        try:
            temporary.write_bytes(response.content)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        manifest.append(
            {
                "filename": filename,
                "source_page": source_page,
                "download_url": url,
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "bytes": len(response.content),
                "sha256": hashlib.sha256(response.content).hexdigest(),
            }
        )
        print(f"OK {filename}: {len(response.content):,} bytes")
    (ROOT / "document_manifest.json").write_text(
        json.dumps({"documents": manifest}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
