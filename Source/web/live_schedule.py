"""On-demand Q-Net schedule lookup for one qualification code.

The official integrated API requires a server-side service key.  Search results
with one match and qualification details each request the official API anew.
Multiple search results reuse short-lived validated responses to stay within
the official API request allowance. No response is persisted to the catalogue.
Nothing returned by this module is written to the catalogue snapshot.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from threading import Event, Lock
from time import monotonic
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


API_URL = "https://apis.data.go.kr/B490007/qualExamSchd/getQualExamSchdList"
SOURCE_URL = "https://www.data.go.kr/data/15074408/openapi.do"
KST = timezone(timedelta(hours=9))
PAGE_SIZE = 50
MAX_RECORDS = 2_000
MAX_PAGES = (MAX_RECORDS + PAGE_SIZE - 1) // PAGE_SIZE
REQUEST_ATTEMPTS = 3
REQUEST_TIMEOUT_SECONDS = 5
SEARCH_CACHE_SECONDS = 15 * 60
SEARCH_FAILURE_CACHE_SECONDS = 30
DAILY_REQUEST_BUDGET = 850


class ScheduleError(Exception):
    """A remote response cannot be trusted as a complete official schedule."""


class RequestBudgetExceeded(ScheduleError):
    """The local request allowance has been reserved for later searches."""


class RemoteRateLimitExceeded(ScheduleError):
    """The official API signalled a request limit."""


@dataclass(frozen=True)
class LookupResult:
    status: str  # live, unavailable, or unconfigured
    events: tuple[dict, ...]
    checked_at_kst: str | None
    reason: str | None
    years: tuple[int, ...]


def official_date(value: object) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    digits = str(value).strip()
    if len(digits) != 8 or not digits.isdigit():
        raise ScheduleError("공식 API 날짜 형식을 확인할 수 없습니다.")
    try:
        return datetime.strptime(digits, "%Y%m%d").date().isoformat()
    except ValueError as exc:
        raise ScheduleError("공식 API 날짜가 유효하지 않습니다.") from exc


def response_items(body: dict) -> list[dict]:
    items = body.get("items") or {}
    if isinstance(items, list):
        records = items
    elif isinstance(items, dict):
        records = items.get("item", [])
    else:
        raise ScheduleError("공식 API 응답 구조를 확인할 수 없습니다.")
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list) or not all(isinstance(item, dict) for item in records):
        raise ScheduleError("공식 API 일정 항목을 확인할 수 없습니다.")
    return records


def normalized_events(record: dict, year: int, code: str, kind: str, index: int) -> list[dict]:
    """Translate documented API dates without guessing absent fields."""
    fields = {str(key).lower(): value for key, value in record.items()}
    source_year = fields.get("implyy")
    if source_year and str(source_year) != str(year):
        raise ScheduleError("요청 연도와 응답 연도가 다릅니다.")
    source_kind = fields.get("qualgbcd")
    if source_kind and str(source_kind).upper() != kind:
        raise ScheduleError("요청 자격구분과 응답 자격구분이 다릅니다.")
    source_code = fields.get("jmcd")
    if source_code and str(source_code).zfill(4) != code:
        raise ScheduleError("요청 종목코드와 응답 종목코드가 다릅니다.")

    title = str(fields.get("description") or "").strip() or None
    if title and "\ufffd" in title:
        title = None
    round_label = str(fields.get("implseq") or "").strip() or None
    output = []
    for phase, prefix, phase_raw in (
        ("written", "doc", "1차" if kind == "S" else "필기"),
        ("practical_or_oral", "prac", "2차" if kind == "S" else "실기 또는 면접"),
    ):
        registration_start = official_date(fields.get(prefix + "regstartdt"))
        registration_end = official_date(fields.get(prefix + "regenddt"))
        exam_start = official_date(fields.get(prefix + "examstartdt") or fields.get(prefix + "examdt"))
        exam_end = official_date(fields.get(prefix + "examenddt"))
        result_date = official_date(fields.get(prefix + "passdt"))
        if not any((registration_start, registration_end, exam_start, exam_end, result_date)):
            continue
        if registration_start and registration_end and registration_end < registration_start:
            raise ScheduleError("공식 API 접수일 순서를 확인할 수 없습니다.")
        if exam_start and exam_end and exam_end < exam_start:
            raise ScheduleError("공식 API 시험일 순서를 확인할 수 없습니다.")
        if result_date and exam_start and result_date < exam_start:
            raise ScheduleError("공식 API 발표일 순서를 확인할 수 없습니다.")
        output.append({
            "id": f"qnet-integrated-live:{year}:{kind}:{code}:{index}:{phase}",
            "source_id": "qnet-integrated-live",
            "source_url": SOURCE_URL,
            "qualification_code": code,
            "qualification_type": kind,
            "exam_title": title,
            "round_label": round_label,
            "phase": phase,
            "phase_raw": phase_raw,
            "schedule_year": str(year),
            "schedule_year_basis": "requested_year",
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_start": exam_start,
            "exam_end": exam_end or exam_start,
            "result_date": result_date,
            "result_date_end": None,
            "quality_issue": None,
            "needs_review": False,
        })
    return output


class LiveScheduleClient:
    def __init__(self, key: str | None = None, *, budget_file: Path | None = None,
                 daily_budget: int = DAILY_REQUEST_BUDGET) -> None:
        self.key = key if key is not None else os.environ.get("DATA_GO_KR_SERVICE_KEY")
        self.budget_file = budget_file
        self.daily_budget = daily_budget
        self._cache_lock = Lock()
        self._search_cache: dict[tuple, tuple[float, LookupResult]] = {}
        self._search_pending: dict[tuple, Event] = {}
        self._scope_cache: dict[tuple, tuple[float, bool | None]] = {}
        self._scope_pending: dict[tuple, Event] = {}
        self._remote_limited_until = 0.0

    def _claim_request(self) -> None:
        """Reserve every HTTP attempt in a process-safe local daily counter."""
        if self.budget_file is None:
            return
        self.budget_file.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.budget_file, timeout=5)) as connection:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS request_budget (day TEXT PRIMARY KEY, used INTEGER NOT NULL)"
                )
                day = datetime.now(KST).date().isoformat()
                connection.execute("INSERT OR IGNORE INTO request_budget(day,used) VALUES (?,0)", (day,))
                used = connection.execute(
                    "SELECT used FROM request_budget WHERE day=?", (day,)
                ).fetchone()[0]
                if used >= self.daily_budget:
                    raise RequestBudgetExceeded()
                connection.execute("UPDATE request_budget SET used=used+1 WHERE day=?", (day,))
                connection.execute("DELETE FROM request_budget WHERE day<>?", (day,))

    def _note_remote_limit(self, daily: bool) -> None:
        if daily:
            now = datetime.now(KST)
            tomorrow = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), KST)
            delay = (tomorrow - now).total_seconds()
        else:
            delay = 60
        with self._cache_lock:
            self._remote_limited_until = max(self._remote_limited_until, monotonic() + delay)

    def _check_remote_limit(self) -> None:
        if monotonic() < self._remote_limited_until:
            raise RemoteRateLimitExceeded()

    @staticmethod
    def _check_result_code(header: dict) -> None:
        # The caller handles rate-limit codes separately to avoid retry storms.
        if str(header.get("resultCode")) != "00":
            raise ScheduleError("공식 API가 정상 응답하지 않았습니다.")

    def _cached(self, cache: dict, pending: dict, cache_key: tuple,
                compute, ttl_for_value):
        """Deduplicate concurrent requests for the same official response."""
        while True:
            with self._cache_lock:
                entry = cache.get(cache_key)
                if entry and entry[0] > monotonic():
                    return entry[1]
                in_progress = pending.get(cache_key)
                if in_progress is None:
                    in_progress = Event()
                    pending[cache_key] = in_progress
                    break
            in_progress.wait()
        try:
            value = compute()
            with self._cache_lock:
                cache[cache_key] = (monotonic() + ttl_for_value(value), value)
            return value
        finally:
            with self._cache_lock:
                pending.pop(cache_key).set()

    def _kind_year_empty(self, kind: str, year: int) -> bool | None:
        """Use a zero-count response only to rule out dates for a whole kind."""
        def probe() -> bool | None:
            query = urlencode({
                "serviceKey": self.key,
                "numOfRows": 1,
                "pageNo": 1,
                "dataFormat": "json",
                "implYy": year,
                "qualgbCd": kind,
            })
            try:
                payload = self._load_page(f"{API_URL}?{query}")
                if not isinstance(payload, dict):
                    raise ScheduleError("공식 API JSON 구조를 확인할 수 없습니다.")
                envelope = payload.get("response", payload)
                header, body = envelope["header"], envelope["body"]
                if not isinstance(header, dict) or not isinstance(body, dict):
                    raise ScheduleError("공식 API가 정상 응답하지 않았습니다.")
                result_code = str(header.get("resultCode"))
                if result_code in {"22", "23"}:
                    self._note_remote_limit(daily=result_code == "22")
                    raise RemoteRateLimitExceeded()
                self._check_result_code(header)
                count = int(body["totalCount"])
                if count < 0:
                    raise ScheduleError("공식 API 총 건수를 확인할 수 없습니다.")
                return count == 0
            except (RequestBudgetExceeded, RemoteRateLimitExceeded):
                raise
            except (OSError, ValueError, KeyError, TypeError, ScheduleError):
                # Exceptions can contain a URL with the service key.
                return None

        return self._cached(
            self._scope_cache, self._scope_pending, (kind, year), probe,
            lambda empty: SEARCH_CACHE_SECONDS if empty is not None else SEARCH_FAILURE_CACHE_SECONDS,
        )

    def lookup_search(self, code: str, kind: str, years: tuple[int, ...]) -> LookupResult:
        """Refresh a search card with bounded repeated API traffic."""
        if not self.key:
            return LookupResult("unconfigured", (), None, "공식 API 인증키가 설정되지 않았습니다.", years)

        def fetch() -> LookupResult:
            try:
                empty_years = {year for year in years if self._kind_year_empty(kind, year) is True}
                return self._lookup(code, kind, years, empty_years)
            except RequestBudgetExceeded:
                return LookupResult("unavailable", (), None, "오늘 공식 API 조회 한도를 보호하기 위해 조회를 중지했습니다.", years)
            except RemoteRateLimitExceeded:
                return LookupResult("unavailable", (), None, "공식 API 호출 제한으로 최신 일정을 확인하지 못했습니다.", years)

        return self._cached(
            self._search_cache, self._search_pending, (code, kind, years), fetch,
            lambda result: SEARCH_CACHE_SECONDS if result.status == "live" else SEARCH_FAILURE_CACHE_SECONDS,
        )

    def _load_page(self, url: str) -> object:
        for attempt in range(REQUEST_ATTEMPTS):
            self._check_remote_limit()
            self._claim_request()
            try:
                with urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                    return json.load(response)
            except HTTPError as exc:
                if exc.code == 429:
                    self._note_remote_limit(daily=False)
                    raise RemoteRateLimitExceeded() from None
                raise
            except (URLError, TimeoutError, ConnectionError):
                if attempt + 1 == REQUEST_ATTEMPTS:
                    raise
        raise AssertionError("Unreachable retry state")

    def lookup(self, code: str, kind: str, years: tuple[int, ...]) -> LookupResult:
        """Always request a fresh code-specific response for exact/detail views."""
        return self._lookup(code, kind, years, set())

    def _lookup(self, code: str, kind: str, years: tuple[int, ...],
                empty_years: set[int]) -> LookupResult:
        if not self.key:
            return LookupResult("unconfigured", (), None, "공식 API 인증키가 설정되지 않았습니다.", years)
        try:
            events = tuple(
                event
                for year in years
                if year not in empty_years
                for index, record in enumerate(self._fetch_year(code, kind, year), start=1)
                for event in normalized_events(record, year, code, kind, index)
            )
            return LookupResult("live", events, datetime.now(KST).isoformat(timespec="seconds"), None, years)
        except RequestBudgetExceeded:
            return LookupResult("unavailable", (), None, "오늘 공식 API 조회 한도를 보호하기 위해 조회를 중지했습니다.", years)
        except RemoteRateLimitExceeded:
            return LookupResult("unavailable", (), None, "공식 API 호출 제한으로 최신 일정을 확인하지 못했습니다.", years)
        except (OSError, ValueError, ScheduleError):
            # Network exceptions may contain a URL with the secret serviceKey.
            # Never stringify or log the underlying exception.
            return LookupResult("unavailable", (), None, "공식 API를 확인하지 못했습니다.", years)

    def _fetch_year(self, code: str, kind: str, year: int) -> list[dict]:
        records: list[dict] = []
        page = 1
        expected_total: int | None = None
        while True:
            query = urlencode({
                "serviceKey": self.key,
                "numOfRows": PAGE_SIZE,
                "pageNo": page,
                "dataFormat": "json",
                "implYy": year,
                "qualgbCd": kind,
                "jmCd": code,
            })
            payload = self._load_page(f"{API_URL}?{query}")
            try:
                if not isinstance(payload, dict):
                    raise ScheduleError("공식 API JSON 구조를 확인할 수 없습니다.")
                envelope = payload.get("response", payload)
                header = envelope["header"]
                body = envelope["body"]
            except (ValueError, KeyError, TypeError) as exc:
                raise ScheduleError("공식 API JSON 응답을 확인할 수 없습니다.") from exc
            if not isinstance(header, dict) or not isinstance(body, dict):
                raise ScheduleError("공식 API JSON 구조를 확인할 수 없습니다.")
            result_code = str(header.get("resultCode"))
            if result_code in {"22", "23"}:
                self._note_remote_limit(daily=result_code == "22")
                raise RemoteRateLimitExceeded()
            self._check_result_code(header)
            try:
                total = int(body["totalCount"])
            except (KeyError, ValueError, TypeError) as exc:
                raise ScheduleError("공식 API 총 건수를 확인할 수 없습니다.") from exc
            if total < 0 or total > MAX_RECORDS:
                raise ScheduleError("공식 API 총 건수를 확인할 수 없습니다.")
            if expected_total is None:
                expected_total = total
            elif total != expected_total:
                raise ScheduleError("공식 API 페이지별 총 건수가 다릅니다.")
            batch = response_items(body)
            records.extend(batch)
            if len(records) >= expected_total:
                if len(records) != expected_total:
                    raise ScheduleError("공식 API 응답 건수가 맞지 않습니다.")
                return records
            if not batch or page >= MAX_PAGES:
                raise ScheduleError("공식 API 페이지가 완전하지 않습니다.")
            page += 1


LIVE_SCHEDULES = LiveScheduleClient(
    budget_file=Path(__file__).resolve().parent.parent / "tmp" / "qnet_api_request_budget.sqlite3"
)


def years_to_check() -> tuple[int, int]:
    year = datetime.now(KST).year
    return (year, year + 1)
