"""Ranked, forgiving name search for the local qualification catalog.

The index contains currently registered private qualifications and national
qualifications not explicitly marked as unoperated. A qualification is also
hidden when its current cumulative acquisition total is officially verified
at 1,000 or fewer. Unknown totals remain visible. Verified former names live
in search_aliases.json.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


ALIASES_PATH = Path(__file__).with_name("search_aliases.json")
FAMILIES = {"all", "private", "national_technical", "national_professional", "public_certification"}
FAMILY_PRIORITY = {
    "national_technical": 0, "national_professional": 1,
    "public_certification": 2, "private": 3,
}
_LOCK = threading.RLock()
_CACHE: tuple[tuple[str, int | None, int | None, str], tuple["SearchEntry", ...]] | None = None
YOUTH_LEADER_GRADE3_ABOLITION_DATE = "2027-01-01"


def current_kst_day() -> str:
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


def displayed_grade(identifier: str, grade: str | None) -> str | None:
    """Reflect the 2027 grade abolition without rewriting historical source rows."""
    if identifier == "NP:청소년지도사" and current_kst_day() >= YOUTH_LEADER_GRADE3_ABOLITION_DATE:
        return "1, 2급"
    return grade


def visible_qualification_sql(connection: sqlite3.Connection, alias: str = "q") -> str:
    """Keep uncertain acquisition totals visible; hide only verified low totals."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", alias):
        raise ValueError("Invalid SQL alias")
    base = (
        f"(({alias}.family = 'private' AND {alias}.status = '등록완료') OR "
        f"({alias}.family <> 'private' AND COALESCE({alias}.status, '') <> '미운영'))"
    )
    if current_kst_day() >= YOUTH_LEADER_GRADE3_ABOLITION_DATE:
        base = f"({base} AND {alias}.id <> 'QN:S:9752')"
    has_evidence = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='qualification_acquisition_evidence'"
    ).fetchone()
    if not has_evidence:
        return base
    return (
        f"({base} AND NOT EXISTS (SELECT 1 FROM qualification_acquisition_evidence acq "
        f"WHERE acq.qualification_id={alias}.id "
        "AND acq.verdict='at_or_below_1000_verified'))"
    )


@dataclass(frozen=True, slots=True)
class SearchAlias:
    display: str
    key: str
    initials: str
    source_url: str
    kind: str


@dataclass(frozen=True, slots=True)
class SearchEntry:
    identifier: str
    name_key: str
    base_name_key: str
    name_tokens: tuple[str, ...]
    initials: str
    family: str
    body_key: str
    registration_key: str
    has_future_schedule: bool
    aliases: tuple[SearchAlias, ...]


def normalize(value: str | None) -> str:
    """Ignore spacing/punctuation and Latin case, including full-width forms."""
    if not value:
        return ""
    return "".join(
        character for character in unicodedata.normalize("NFKC", value).casefold()
        if character.isalnum()
    )


def initials(value: str) -> str:
    """Return Hangul initial consonants, preserving Latin letters and digits."""
    return "".join(
        chr(0x1100 + (ord(character) - 0xAC00) // 588)
        if "가" <= character <= "힣" else character
        for character in value
    )


def _is_initial_query(value: str) -> bool:
    return (
        any("\u1100" <= character <= "\u1112" for character in value)
        and all("\u1100" <= character <= "\u1112" or character.isascii() and character.isalnum()
                for character in value)
    )


def _has_initial(value: str) -> bool:
    return any("\u1100" <= character <= "\u1112" for character in value)


def _mixed_score(value: str, value_initials: str, query: str, *, alias: bool) -> int | None:
    """Match mixed syllables and initials, such as 산안ㄱ in 산업안전기사."""
    if len(query) < 2 or not _has_initial(query):
        return None
    start = None
    position = 0
    for character in query:
        while position < len(value):
            candidate = (
                value_initials[position] if "\u1100" <= character <= "\u1112"
                else value[position]
            )
            if candidate == character:
                if start is None:
                    start = position
                position += 1
                break
            position += 1
        else:
            return None
    return (65 if alias else 55) + min(position - start - len(query), 20) * 2 + min(start, 20) * 10


def _sequence_span(haystack: str, needle: str) -> tuple[int, int] | None:
    """Find ordered abbreviated syllables, such as 정처기 in 정보처리기사."""
    start = haystack.find(needle[0])
    if start < 0:
        return None
    position = start + 1
    for character in needle[1:]:
        found = haystack.find(character, position)
        if found < 0:
            return None
        position = found + 1
    return start, position - start


def _name_score(value: str, query: str, *, alias: bool) -> int | None:
    if not value:
        return None
    if value == query:
        return 1 if alias else 0
    if value.startswith(query):
        return 25 if alias else 10
    if query in value:
        return 40 if alias else 30
    if len(query) < 2:
        return None
    span = _sequence_span(value, query)
    if span is None:
        return None
    start, width = span
    return (60 if alias else 50) + min(width - len(query), 20) * 2 + min(start, 20) * 10


def _initial_score(value: str, query: str, *, alias: bool) -> int | None:
    if value == query:
        return 20 if alias else 5
    if value.startswith(query):
        return 27 if alias else 12
    if query in value:
        return 45 if alias else 35
    if len(query) < 2:
        return None
    span = _sequence_span(value, query)
    if span is None:
        return None
    start, width = span
    return (75 if alias else 70) + min(width - len(query), 20) * 2 + min(start, 20)


def _file_mtime(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _database_path(connection: sqlite3.Connection) -> Path | None:
    for _, name, path in connection.execute("PRAGMA database_list"):
        if name == "main" and path:
            return Path(path)
    return None


def _read_aliases(connection: sqlite3.Connection) -> dict[str, tuple[SearchAlias, ...]]:
    if not ALIASES_PATH.exists():
        return {}
    raw = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("search_aliases.json must be a list")
    code_to_id = dict(connection.execute(
        "SELECT qnet_code, qualification_id FROM qnet_catalog_map"
    ))
    by_id: dict[str, list[SearchAlias]] = {}
    seen: set[tuple[str, str]] = set()
    for record in raw:
        if not isinstance(record, dict):
            continue
        identifier = code_to_id.get(str(record.get("qnet_code", "")))
        if not identifier and record.get("qualification_id"):
            target = connection.execute(
                "SELECT id FROM qualification WHERE id=? AND "
                "((family = 'private' AND status='등록완료') OR "
                "(family <> 'private' AND COALESCE(status,'') <> '미운영'))",
                (record["qualification_id"],),
            ).fetchone()
            identifier = target[0] if target else None
        if not identifier and record.get("qualification_name"):
            candidates = connection.execute(
                "SELECT id FROM qualification WHERE name=? AND family=? AND "
                "((family = 'private' AND status='등록완료') OR "
                "(family <> 'private' AND COALESCE(status,'') <> '미운영'))",
                (record["qualification_name"], record.get("family", "national_technical")),
            ).fetchall()
            if len(candidates) == 1:
                identifier = candidates[0][0]
        if not identifier or not isinstance(record.get("aliases"), list):
            continue
        kind = record.get("alias_kind", "former_name")
        if kind not in ("former_name", "abbreviation", "grade", "official_exam_name",
                        "future_name", "display_name", "related_qualification"):
            continue
        for display in record["aliases"]:
            if not isinstance(display, str):
                continue
            key = normalize(display)
            if not key or (identifier, key) in seen:
                continue
            seen.add((identifier, key))
            by_id.setdefault(identifier, []).append(SearchAlias(
                display, key, initials(key), str(record.get("source_url") or ""), kind
            ))
    return {identifier: tuple(aliases) for identifier, aliases in by_id.items()}


def _grade_aliases(name: str, grade: str | None) -> tuple[SearchAlias, ...]:
    """Let a registered private grade be searched with its qualification name."""
    if not grade or grade.strip() in {"없음", "등급없음", "해당없음"}:
        return ()
    output = []
    seen = set()
    variants = [name]
    latin = re.fullmatch(r"(.+?)\s*\(([A-Za-z][A-Za-z0-9 ._-]{1,30})\)\s*", name)
    if latin:
        variants.extend((latin.group(1).strip(), latin.group(2).strip()))
    for part in re.split(r"[,/|;·\n]+", grade):
        label = part.strip()
        if not label or len(label) > 25:
            continue
        suffix = label
        for prefix in sorted(variants, key=len, reverse=True):
            if label.startswith(prefix):
                suffix = label[len(prefix):].strip()
                break
        if not suffix:
            continue
        for base in variants:
            display = f"{base} {suffix}"
            key = normalize(display)
            if key == normalize(name) or key in seen:
                continue
            seen.add(key)
            output.append(SearchAlias(display, key, initials(key), "", "grade"))
    return tuple(output)


def _national_professional_grade_aliases(name: str, grade: str | None) -> tuple[SearchAlias, ...]:
    """Index explicit numbered professional grades in either common word order."""
    numbers: set[int] = set()
    for match in re.finditer(r"(?<!\d)(\d{1,2}(?:\s*,\s*\d{1,2})*)\s*급", grade or ""):
        numbers.update(int(part.strip()) for part in match.group(1).split(","))
    for match in re.finditer(r"(?<!\d)(\d{1,2})\s*[~～\-–—∼]\s*(\d{1,2})\s*급", grade or ""):
        low, high = sorted((int(match.group(1)), int(match.group(2))))
        if high - low <= 20:
            numbers.update(range(low, high + 1))
    result: list[SearchAlias] = []
    for number in sorted(number for number in numbers if 1 <= number <= 20):
        for display in (f"{name} {number}급", f"{number}급 {name}"):
            key = normalize(display)
            result.append(SearchAlias(display, key, initials(key), "", "grade"))
    return tuple(result)


def _base_name_with_latin_suffix(name: str) -> str:
    """Treat a trailing Latin label in parentheses as an alternate exact name."""
    match = re.fullmatch(r"(.+?)\s*\([A-Za-z][A-Za-z0-9 ._-]{1,30}\)\s*", name)
    return normalize(match.group(1)) if match else ""


def _build_index(connection: sqlite3.Connection) -> tuple[SearchEntry, ...]:
    aliases = _read_aliases(connection)
    has_events = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exam_event'"
    ).fetchone()
    today = current_kst_day()
    future_ids = ({row[0] for row in connection.execute(
        "SELECT DISTINCT qualification_id FROM exam_event "
        "WHERE qualification_id IS NOT NULL AND exam_start IS NOT NULL "
        "AND COALESCE(exam_end,exam_start)>=? "
        "AND (exam_end IS NULL OR exam_end>=exam_start) "
        "AND (result_date IS NULL OR result_date>=exam_start)", (today,)
    )} if has_events else set())
    has_grade = any(row[1] == "grade" for row in connection.execute(
        "PRAGMA table_info(qualification)"
    ))
    grade_column = "q.grade" if has_grade else "NULL"
    rows = connection.execute(f"""
        SELECT q.id, q.name, q.family, q.managing_body, q.registration_number,
               {grade_column} AS grade
        FROM qualification q
        WHERE {visible_qualification_sql(connection)}
    """)
    entries: list[SearchEntry] = []
    for identifier, name, family, body, registration, grade in rows:
        grade = displayed_grade(identifier, grade)
        key = normalize(name)
        combined_aliases = (aliases.get(identifier, ())
                            + (_grade_aliases(name, grade) if family == "private" else ())
                            + (_national_professional_grade_aliases(name, grade)
                               if family == "national_professional" else ()))
        entries.append(SearchEntry(
            identifier=identifier,
            name_key=key,
            base_name_key=_base_name_with_latin_suffix(name),
            name_tokens=tuple(normalize(token) for token in re.findall(
                r"[가-힣A-Za-z0-9]+", unicodedata.normalize("NFKC", name)
            )),
            initials=initials(key),
            family=family,
            body_key=normalize(body),
            registration_key=normalize(registration),
            has_future_schedule=identifier in future_ids,
            aliases=tuple(alias for alias in combined_aliases if alias.key != key),
        ))
    return tuple(entries)


def _get_index(connection: sqlite3.Connection) -> tuple[SearchEntry, ...]:
    global _CACHE
    database_path = _database_path(connection)
    cache_key = (
        str(database_path) if database_path else f":memory:{id(connection)}",
        _file_mtime(database_path) if database_path else None,
        _file_mtime(ALIASES_PATH),
        current_kst_day(),
    )
    with _LOCK:
        if _CACHE is None or _CACHE[0] != cache_key:
            _CACHE = (cache_key, _build_index(connection))
        return _CACHE[1]


def search_matches(
    connection: sqlite3.Connection, query: str, family: str = "all"
) -> list[dict[str, str | int | None]]:
    """Return IDs ordered by relevance, with a verified matched former name.

    Each result is ``{'id': str, 'score': int, 'matched_alias': str | None}``.
    Lower scores are more relevant. This intentionally returns all matches so
    the caller can calculate the total and paginate after filtering status.
    """
    if family not in FAMILIES:
        raise ValueError(f"Unknown qualification family: {family}")
    key = normalize(query[:120])
    if not key:
        return []
    initial_query = _is_initial_query(key)
    mixed_query = _has_initial(key) and not initial_query
    matches: list[tuple[int, int, int, int, str, str | None, str | None]] = []
    for entry in _get_index(connection):
        if family != "all" and family != entry.family:
            continue
        score = (
            _initial_score(entry.initials, key, alias=False) if initial_query
            else _mixed_score(entry.name_key, entry.initials, key, alias=False) if mixed_query
            else _name_score(entry.name_key, key, alias=False)
        )
        if key == entry.base_name_key:
            score = 0
        if not initial_query and not mixed_query and key in entry.name_tokens:
            # A full first word is more useful than a full word buried later
            # in an unrelated qualification name (COS vs. K-COS BM Master).
            token_score = 8 if entry.name_tokens[0] == key else 28
            score = min(score, token_score) if score is not None else token_score
        matched_alias: str | None = None
        matched_alias_kind: str | None = None
        for alias in entry.aliases:
            if alias.kind == "grade":
                alias_score = 0 if alias.key == key else None
            elif alias.kind == "related_qualification" and alias.key == key:
                # The related entry is the public exam; its exact title remains distinct.
                alias_score = -1
            elif initial_query:
                alias_score = _initial_score(alias.initials, key, alias=True)
            elif mixed_query:
                alias_score = _mixed_score(alias.key, alias.initials, key, alias=True)
            else:
                alias_score = _name_score(alias.key, key, alias=True)
            if alias_score is not None and (score is None or alias_score < score):
                score = alias_score
                matched_alias = alias.display
                matched_alias_kind = alias.kind
        if score is None and not initial_query:
            if entry.registration_key == key:
                score = 85
            elif key in entry.body_key:
                score = 90
        if score is not None:
            matches.append((
                score, FAMILY_PRIORITY.get(entry.family, 3),
                0 if entry.has_future_schedule else 1,
                len(entry.name_key), entry.identifier, matched_alias, matched_alias_kind,
            ))
    matches.sort()
    return [
        {"id": identifier, "score": score, "matched_alias": matched_alias,
         "matched_alias_kind": matched_alias_kind}
        for score, _, _, _, identifier, matched_alias, matched_alias_kind in matches
    ]


def search_ids(connection: sqlite3.Connection, query: str, family: str = "all") -> list[str]:
    """Convenience wrapper for callers needing only ranked IDs."""
    return [match["id"] for match in search_matches(connection, query, family)]


def name_matches(name: str | None, query: str) -> bool:
    """Apply the same abbreviated-name matching to unlinked exam rows."""
    key = normalize(query[:120])
    value = normalize(name)
    if not key or not value:
        return False
    if _is_initial_query(key):
        return _initial_score(initials(value), key, alias=False) is not None
    if _has_initial(key):
        return _mixed_score(value, initials(value), key, alias=False) is not None
    return _name_score(value, key, alias=False) is not None


def former_names(connection: sqlite3.Connection, identifier: str) -> list[dict[str, str]]:
    """Return verified former names and their official change notice."""
    return [
        {"name": alias.display, "source_url": alias.source_url}
        for alias in _read_aliases(connection).get(identifier, ())
        if alias.kind == "former_name"
    ]
