"""Count missing future dates with verified source guidance, without implying no exam."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "web"))
import server
from search_index import visible_qualification_sql
from audit_schedule_coverage import future_evidence_ids


def main() -> None:
    with server.connect() as connection:
        today = server.date_today()
        dated, preliminary_only = future_evidence_ids(connection, today)
        qnet = {row[0] for row in connection.execute(
            "SELECT qualification_id FROM qnet_catalog_map"
        )}
        rows = connection.execute(
            f"SELECT q.id,q.name,q.family,q.managing_body,q.website FROM qualification q "
            f"WHERE {visible_qualification_sql(connection)}"
        )
        counts: dict[str, Counter] = {}
        unresolved_private = Counter()
        for identifier, name, family, issuer, website in rows:
            bucket = "qnet" if identifier in qnet else family
            state = counts.setdefault(bucket, Counter())
            state["visible"] += 1
            if identifier in dated:
                state["saved_future_or_ongoing_date"] += 1
                continue
            state["without_saved_future_date"] += 1
            if identifier in preliminary_only:
                state["preliminary_window_only"] += 1
            source = server.schedule_source_for({
                "id": identifier, "name": name, "family": family,
                "managing_body": issuer, "website": website,
            })
            if source.get("note") and source.get("url"):
                state[f"source_note:{source.get('kind', 'unspecified')}"] += 1
            else:
                state["no_verified_schedule_note"] += 1
                if family == "private":
                    unresolved_private[issuer or "(기관명 없음)"] += 1
    output = {
        "as_of_kst": datetime.now(server.KST).isoformat(timespec="seconds"),
        "meaning": "An announced multi-day exam window without an exact subject date is counted in preliminary_window_only and without_saved_future_date, not saved_future_or_ongoing_date. A source note explains the checked official page or method, not that every individual qualification was inspected or has no exam.",
        "by_scope": {key: dict(value) for key, value in sorted(counts.items())},
        "top_private_issuers_without_a_source_note": [
            {"issuer": issuer, "qualifications": number}
            for issuer, number in unresolved_private.most_common(30)
        ],
    }
    target = ROOT / "audit_schedule_explanations_20261125.json"
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output["by_scope"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
