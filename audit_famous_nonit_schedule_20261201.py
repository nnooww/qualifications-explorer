"""Audit popular non-IT qualifications' saved next dates and official pointers.

The audit is read-only. It never turns an issuer's date for a similarly named
registration into an exam event for another qualification.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402


POPULAR_IDS = (
    "NP:공인중개사",
    "NP:감정평가사",
    "NP:세무사",
    "NP:변리사",
    "NP:관세사",
    "NP:사회복지사",
    "NP:요양보호사",
    "PUBLIC:history-exam",
    "NT:기사:전기기사",
    "NT:기사:산업안전기사",
    "NT:기능사:한식조리기능사",
    "NT:기능사:지게차운전기능사",
    "NP:소방안전관리자",
    "P:2012-0587",
    "NP:건축사",
    "NP:법무사",
    "NP:간호조무사",
    "NP:자동차운전면허",
    "NP:버스운전자격",
    "NP:화물운송종사자격",
    "NP:택시운전자격",
    "P:2008-0118",
    "P:2020-005716",
)


def audit() -> dict:
    today = server.date_today()
    output = []
    with closing(server.connect()) as connection:
        for identifier in POPULAR_IDS:
            row = connection.execute(
                "SELECT id,name,family,grade,managing_body,website "
                "FROM qualification WHERE id=?", (identifier,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Qualification missing: {identifier}")
            qualification = dict(row)
            events = [dict(event) for event in connection.execute(
                "SELECT e.round_label,e.phase,e.registration_start,e.registration_end,"
                "e.exam_start,e.exam_end,e.result_date,e.source_id,s.source_url "
                "FROM exam_event e JOIN source_dataset s ON s.id=e.source_id "
                "WHERE e.qualification_id=? AND e.exam_start IS NOT NULL "
                "AND COALESCE(e.exam_end,e.exam_start)>=? "
                "AND (e.exam_end IS NULL OR e.exam_end>=e.exam_start) "
                "AND (e.result_date IS NULL OR e.result_date>=e.exam_start) "
                "ORDER BY e.exam_start,e.phase", (identifier, today)
            )]
            if any(not event["source_url"] for event in events):
                raise ValueError(f"Future event lacks an official source: {identifier}")
            by_phase: dict[str, list[dict]] = defaultdict(list)
            for event in events:
                by_phase[event["phase"]].append(event)
            chosen = server.next_saved_event(connection, identifier)
            source_note = server.schedule_source_for(qualification)
            output.append({
                "id": identifier,
                "name": qualification["name"],
                "family": qualification["family"],
                "issuer": qualification["managing_body"],
                "grade": qualification["grade"],
                "future_event_count": len(events),
                "next_exam_start": chosen["exam_start"] if chosen else None,
                "next_exam_status": (
                    "upcoming" if chosen and chosen["exam_start"] > today
                    else "ongoing" if chosen else None
                ),
                "future_by_phase": {
                    phase: {
                        "count": len(phase_events),
                        "next_event": min(
                            phase_events,
                            key=lambda event: (event["exam_start"] <= today,
                                               event["exam_start"]),
                        ),
                    }
                    for phase, phase_events in sorted(by_phase.items())
                },
                "without_future_date_official_pointer": (
                    {key: source_note.get(key) for key in
                     ("url", "kind", "status_label", "note")}
                    if not events else None
                ),
            })
    by_id = {row["id"]: row for row in output}
    if by_id["P:2012-0587"]["next_exam_start"] is None:
        raise ValueError("Official KCA barista schedule unexpectedly missing")
    if by_id["P:2020-005716"]["next_exam_start"] is not None:
        raise ValueError("KCA barista schedule was attached to a distinct 3rd-grade qualification")
    return {
        "checked_at_kst": datetime.now(server.KST).isoformat(timespec="seconds"),
        "as_of_date_kst": today,
        "scope": "Popular non-IT qualifications' saved future dates and official schedule pointers",
        "qualification_count": len(output),
        "with_saved_future_date": sum(row["next_exam_start"] is not None for row in output),
        "without_saved_future_date": sum(row["next_exam_start"] is None for row in output),
        "identity_guard": "KCA 바리스타 P:2012-0587 and 커피관리바리스타 P:2020-005716 are distinct registrations; dates are not copied between them.",
        "new_event_rows": 0,
        "database_writes": 0,
        "qualifications": output,
    }


if __name__ == "__main__":
    result = audit()
    target = ROOT / "audit_famous_nonit_schedule_20261201.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in (
        "checked_at_kst", "qualification_count", "with_saved_future_date",
        "without_saved_future_date", "new_event_rows", "database_writes")}, ensure_ascii=False))
