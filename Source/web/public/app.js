'use strict';

const $ = (selector) => document.querySelector(selector);
const refs = {
  total: $('#stat-total'),
  searchForm: $('#search-form'), search: $('#search-input'), family: $('#family-select'),
  quickSearch: $('.quick-search'),
  familyTabs: $('.category-tabs'),
  results: $('#results'), resultsCount: $('#results-count'),
  sortNote: $('#sort-note'),
  prev: $('#page-prev'), next: $('#page-next'), pageLabel: $('#page-label'),
  backdrop: $('#detail-backdrop'), detailPanel: $('#detail-panel'),
  detailClose: $('#detail-close'), detailContent: $('#detail-content'),
};

const state = {
  qualificationPage: 1,
  qualificationRequest: null,
  detailRequest: null,
  detailId: null,
  detailData: null,
  qualificationItems: new Map(),
  showAllEvents: false,
  previousFocus: null,
  focusResultsAfterLoad: false,
};

const countFormat = new Intl.NumberFormat('ko-KR');
const validFamilies = new Set(['national_technical', 'national_professional', 'public_certification', 'private', 'registration_open']);

function updateFamilyTabs() {
  refs.familyTabs.querySelectorAll('[data-family]').forEach((tab) => {
    const selected = tab.dataset.family === refs.family.value;
    tab.classList.toggle('selected', selected);
    tab.setAttribute('aria-pressed', String(selected));
  });
}

function restoreLocation() {
  const params = new URLSearchParams(window.location.search);
  refs.search.value = (params.get('q') || '').slice(0, 120);
  const family = params.get('family') || '';
  refs.family.value = validFamilies.has(family) ? family : '';
  updateFamilyTabs();
  const page = params.get('page') || '1';
  state.qualificationPage = /^\d+$/.test(page) ? Math.min(100000, Math.max(1, Number(page))) : 1;
  return (params.get('id') || '').slice(0, 120);
}

function syncLocation(mode = 'replace') {
  const url = new URL(window.location.href);
  const query = refs.search.value.trim();
  if (query) url.searchParams.set('q', query);
  else url.searchParams.delete('q');
  if (refs.family.value) url.searchParams.set('family', refs.family.value);
  else url.searchParams.delete('family');
  if (state.qualificationPage > 1) url.searchParams.set('page', String(state.qualificationPage));
  else url.searchParams.delete('page');
  if (state.detailId) url.searchParams.set('id', state.detailId);
  else url.searchParams.delete('id');
  const next = `${url.pathname}${url.search}${url.hash}`;
  const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (next !== current) window.history[mode === 'push' ? 'pushState' : 'replaceState'](null, '', next);
}

function setBackgroundInert(inert) {
  for (const element of [$('.skip-link'), $('.site-header'), $('main'), $('.site-footer')]) {
    if (element) element.inert = inert;
  }
}

function escapeMarkup(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character]);
}

function escapeHtml(value) {
  return escapeMarkup(String(value ?? '').replace(/[ \t]*·[ \t]*/g, ', '));
}

function safeUrl(value) {
  if (!value) return null;
  const input = String(value).trim();
  if (!input) return null;
  try {
    const url = new URL(/^https?:\/\//i.test(input) ? input : `https://${input}`);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function link(url, text, className = 'text-link') {
  const href = safeUrl(url);
  return href ? `<a class="${className}" href="${escapeMarkup(href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(text)}</a>` : '';
}

function familyInfo(family) {
  return {
    national_technical: ['국가기술자격', 'technical'],
    national_professional: ['국가전문자격', 'professional'],
    public_certification: ['공공 시험', 'certification'],
    private: ['등록 민간자격', 'private'],
  }[family] || ['자격', 'neutral'];
}

function managingBodyLabel(family) {
  return family === 'private' ? '자격관리기관'
    : family === 'public_certification' ? '주관기관' : '시행기관';
}

function phaseLabel(phase) {
  return {
    written: '필기', practical: '실기', practical_or_oral: '실기 및 면접',
    unspecified: '시험',
  }[phase] || '시험';
}

function dateText(value) {
  if (!value) return '아직 확인 못함';
  const text = String(value).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text.replaceAll('-', '.');
  return text;
}

function dateRange(start, end, missing = '아직 확인 못함') {
  if (!start && !end) return missing;
  if (!start) return dateText(end);
  if (!end || start === end) return dateText(start);
  return `${dateText(start)} ~ ${dateText(end)}`;
}

function registrationRawText(value) {
  return String(value || '').replace(/(^|[^\p{L}\p{N}])['’‘](\d{2})\.(?=\d{1,2}\.)/gu,
    (_, prefix, year) => `${prefix}${Number(year) < 50 ? '20' : '19'}${year}.`);
}

function compactCardDateRange(start, end) {
  if (start && end && start !== end && /^\d{4}-\d{2}-\d{2}$/.test(start)
      && /^\d{4}-\d{2}-\d{2}$/.test(end) && start.slice(0, 4) === end.slice(0, 4)) {
    return `${dateText(start)} ~ ${dateText(end).slice(5)}`;
  }
  return dateRange(start, end);
}

function todayKst() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date()).map(({ type, value }) => [type, value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}

function checkedAtText(value) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const parts = Object.fromEntries(new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  }).formatToParts(date).map(({ type, value: part }) => [type, part]));
  return `${parts.year}.${parts.month}.${parts.day} ${parts.hour}:${parts.minute} KST`;
}

function publishedNoDateStatus(lookup) {
  if (lookup?.date_state !== 'checked_no_date') return '';
  const label = lookup.status_label || '';
  if (label === '아직 일정 공개 안됨') return '일정 공개 안됨';
  return lookup.related_qualification_id || /미시행|별도 시험 없음|폐지 예정/.test(label)
    ? label : '';
}

function reviewedCalendarStatus(lookup) {
  return lookup?.date_state === 'unverified'
    && lookup.source_kind === 'issuer_calendar'
    && lookup.calendar_checked_period
    ? '확인한 달력에 시험일 없음' : '';
}

function missingEventDateLabel(event, field) {
  return event.unpublished_date_fields?.includes(field)
    ? '일정 공개 안됨' : '아직 확인 못함';
}

function scheduleLookupMarkup(qualification) {
  const lookup = qualification.schedule_lookup;
  if (!lookup) return '';
  const labels = {
    live: ['공식 API 확인', '공식 일정 API에서 조회한 결과입니다.'],
    stored: ['저장된 일정', '공식 자료에서 가져온 일정입니다.'],
    unavailable: ['공식 API 조회 불가', '지금 공식 일정 API에서 확인하지 못했습니다. 시험이 없다는 뜻은 아닙니다.'],
    unsupported: ['기관별 공고 확인 필요', '이 자격은 Q-Net 통합 일정 API 제공 범위 밖입니다.'],
    empty: ['아직 확인 못함', '공식 API에는 일정이 없고 다른 공식 공고는 추가 확인이 필요합니다.'],
    partial: ['아직 확인 못함', '공식 API에 일부 정보만 있어 시험 날짜는 추가 확인이 필요합니다.'],
  };
  const sourceDetails = {
    no_common_exam: ['공통 시험일 없음', '공식 취득 절차를 확인해 주세요.'],
    on_demand_exam: ['개인별 시험 안내', '기관의 공식 안내에서 응시 방식을 확인해 주세요.'],
    issuer_exam_guide: ['과정별 시험 안내', '기관의 공식 과정에서 응시 방식을 확인해 주세요.'],
    official_course_online_exam: ['과정별 온라인 시험 안내', '해당 자격의 과정에서 응시 가능 시점을 확인해 주세요.'],
    issuer_course_guide: ['발급기관 과정 안내', '발급기관이 안내한 수강 경로에서 평가 방식을 확인해 주세요.'],
    academic_assessment: ['과정별 평가 안내', '소속 과정의 평가일을 확인해 주세요.'],
    course_schedule: ['수강반별 일정 안내', '본인의 수강반 일정과 응시 대상 여부를 확인해 주세요.'],
    preliminary_window: ['시험 예정 시기 발표', '정확한 시험일은 아직 발표되지 않았습니다.'],
    institution_exam_calendar_unconfirmed: ['기관 공통 일정 안내', '이 자격의 시행 여부는 별도 공고에서 확인해 주세요.'],
    official_registered_list: ['기관 자격 목록 확인', '등록 여부와 시험 일정은 각각 확인해 주세요.'],
    pqi_registration: ['PQI 등록정보 확인', '시험 일정은 발급기관의 공고에서 확인해 주세요.'],
    registration_record: ['PQI 등록정보 확인', '시험 일정은 발급기관의 공고에서 확인해 주세요.'],
    provider_access_limited: ['기관 공고 확인 제한', '현재 공개된 기관 페이지에서 시험 날짜를 확인하지 못했습니다.'],
    issuer_home: ['발급기관 안내', '해당 자격의 시험 공고를 기관에서 확인해 주세요.'],
    issuer_notice: ['발급기관 공고', '해당 자격의 시행 여부와 날짜를 공고에서 확인해 주세요.'],
    issuer_calendar: ['기관 시험표 안내', '공식 시험표에서 이 자격의 일정을 확인해 주세요.'],
    issuer_recurring_exam_guide: ['정기 검정 안내', '해당 자격의 응시 가능 여부는 기관에서 확인해 주세요.'],
    issuer_course_exam_schedule: ['수강반별 시험일정', '해당 수강반의 시험기간을 확인해 주세요.'],
    issuer_member_school_notice: ['회원교 시험 공고', '해당 자격과 회원교의 응시 대상을 확인해 주세요.'],
  };
  const details = sourceDetails[lookup.source_kind] || labels[lookup.status];
  if (!details) return '';
  const specialStatus = publishedNoDateStatus(lookup);
  const calendarStatus = reviewedCalendarStatus(lookup);
  const title = qualification.next_exam_is_preliminary_window
    ? '사전공고 시험 기간'
    : specialStatus || calendarStatus || (lookup.date_state === 'no_common_exam' ? '공통 시험일 없음'
      : lookup.date_state === 'checked_no_date' ? '일정 공개 안됨'
      : lookup.date_state === 'unverified' ? '아직 확인 못함'
      : lookup.status !== 'live' && lookup.status_label
        ? lookup.status_label.replaceAll('미확인', '확인 필요') : details[0]);
  const rawExplanation = lookup.status === 'stored' && qualification.next_exam_start
    ? '공식 공고에 저장된 일정입니다. 최신 변경은 공식 출처에서 확인해 주세요.'
    : lookup.status !== 'live' && typeof lookup.reason === 'string' && lookup.reason.trim()
      ? lookup.reason : details[1];
  const explanation = lookup.date_state === 'unverified'
    ? lookup.status === 'empty' || lookup.status === 'partial' ? labels[lookup.status][1]
      : calendarStatus ? rawExplanation
        : '다음 시험 날짜를 공식 공고에서 아직 확인하지 못했습니다. 시험이 없다는 뜻은 아닙니다.'
    : rawExplanation.includes('미확인')
      ? '확인한 공식 자료에 다음 시험 날짜가 아직 공개되지 않았습니다. 새 공고는 공식 출처에서 확인해 주세요.'
      : rawExplanation;
  const checked = checkedAtText(lookup.checked_at_kst);
  const sourceLabel = lookup.source_label || (lookup.source_kind === 'issuer_home'
    ? '시행기관 홈페이지' : lookup.status === 'unsupported' ? '시행기관 공식 안내' : '공식 일정 API');
  const source = ['live', 'empty', 'partial', 'stored', 'unsupported', 'unavailable'].includes(lookup.status) && lookup.source_url
    ? link(lookup.source_url, sourceLabel) : '';
  const registration = lookup.registration_url && lookup.registration_url !== lookup.source_url
    ? link(lookup.registration_url, 'PQI 등록정보') : '';
  const issuer = lookup.status === 'unsupported' && !source && qualification.website
    ? link(qualification.website, '시행기관 홈페이지') : '';
  const related = lookup.related_qualification_id
    ? `<button type="button" class="related-detail-button" data-related-qualification="${escapeMarkup(lookup.related_qualification_id)}">${escapeHtml(lookup.related_qualification_label || '관련 시험 일정 보기')}</button>` : '';
  const links = [source, registration, issuer, related].filter(Boolean).join(' ');
  const checkedLabel = ['empty', 'partial'].includes(lookup.status) ? 'Q-Net API 확인'
    : lookup.status === 'stored' && qualification.qnet_live_lookup_attempted ? 'Q-Net 확인' : '확인';
  return `<div class="schedule-status ${escapeMarkup(lookup.status)}"><strong>${escapeHtml(title)}</strong><span>${escapeHtml(explanation)}</span>${checked ? `<small>${checkedLabel} ${escapeHtml(checked)}</small>` : ''}${links ? `<span class="schedule-status-links">${links}</span>` : ''}</div>`;
}

async function getJson(url, signal) {
  const response = await fetch(url, { signal, headers: { Accept: 'application/json' } });
  let data;
  try { data = await response.json(); } catch { throw new Error('서버 응답을 읽을 수 없습니다.'); }
  if (!response.ok) throw new Error(data.error || '자료를 불러오지 못했습니다.');
  return data;
}

async function loadStats() {
  try {
    const data = await getJson('/api/stats');
    refs.total.textContent = countFormat.format(data.total_qualifications ?? 0);
  } catch {
    refs.total.textContent = '—';
  }
}

function resultMarkup(item) {
  const [familyName, familyClass] = familyInfo(item.family);
  const category = item.qualification_category || item.grade;
  const field = item.field_name;
  const categoryTag = category && category !== familyName
    ? `<span class="tag neutral">${escapeHtml(category)}</span>` : '';
  const fieldTag = field
    ? `<span class="tag field">분야: ${escapeHtml(field)}</span>` : '';
  const ministryLabel = item.family === 'national_professional' ? '소관부처'
    : item.family === 'private' ? '주무부처' : null;
  const ministryTag = !field && ministryLabel && item.ministry
    ? `<span class="tag field">${ministryLabel}: ${escapeHtml(item.ministry)}</span>` : '';
  const managingBody = item.managing_body
    ? `<span class="result-sub">${managingBodyLabel(item.family)}: ${escapeHtml(item.managing_body)}</span>` : '';
  const aliasLabel = item.matched_alias_kind === 'abbreviation' ? '약칭'
    : item.matched_alias_kind === 'grade' ? '등급명'
    : item.matched_alias_kind === 'official_exam_name' ? '현재 시험 명칭'
    : item.matched_alias_kind === 'future_name' ? '2027년 시험 명칭'
    : item.matched_alias_kind === 'display_name' ? '다른 표기'
    : item.matched_alias_kind === 'related_qualification' ? '관련 자격' : '이전 명칭';
  const alias = item.matched_alias && item.matched_alias !== item.name
    ? `<span class="result-alias">${aliasLabel}: ${escapeHtml(item.matched_alias)}</span>` : '';
  const lookupStatus = item.schedule_lookup?.status;
  const dateState = item.schedule_lookup?.date_state;
  const calendarStatus = reviewedCalendarStatus(item.schedule_lookup);
  const liveHint = item.qnet_live_lookup_available && !item.qnet_live_lookup_attempted && refs.search.value.trim()
    ? '<span class="result-sub">상세에서 Q-Net 최신 일정 조회</span>' : '';
  const hasNextExam = lookupStatus !== 'empty' && Boolean(item.next_exam_start || item.next_exam_end);
  const preliminaryWindow = hasNextExam && Boolean(item.next_exam_is_preliminary_window);
  const documentReview = hasNextExam && String(item.next_exam_title || '').includes('청소년지도사 2급 서류심사');
  const nonDateLabels = {
    no_common_exam: '취득 절차',
    on_demand_exam: '시험 방식',
    issuer_exam_guide: '시험 안내',
    official_course_online_exam: '시험 방식',
    issuer_course_guide: '과정 안내',
    academic_assessment: '평가 방식',
    preliminary_window: '시험 예정 시기',
    institution_exam_calendar_unconfirmed: '기관 공통 일정',
    official_registered_list: '기관 자격 목록',
    pqi_registration: '등록정보',
    registration_record: '등록정보',
    provider_access_limited: '공식 확인 범위',
    issuer_notice: '기관 공고',
    issuer_calendar: '기관 시험표',
    issuer_recurring_exam_guide: '정기 검정 안내',
    issuer_course_exam_schedule: '수강반 시험일정',
    issuer_member_school_notice: '회원교 시험 공고',
    rolling_exam: '상시검정',
  };
  const requestedGrade = item.next_exam_requested_grade ? `${item.next_exam_requested_grade}급 ` : '';
  const nextLabel = documentReview ? '다음 서류심사 기간'
    : preliminaryWindow ? '사전공고 시험 기간'
    : !hasNextExam
    ? `${requestedGrade}${nonDateLabels[item.schedule_lookup?.source_kind] || '시험일정'}`
    : item.next_exam_status === 'ongoing' ? '진행 중인 시험 기간' : '다음 시험 기간';
  const nextPhase = hasNextExam && item.next_exam_phase && item.next_exam_phase !== 'unspecified'
    ? `, ${phaseLabel(item.next_exam_phase)}` : '';
  const statusLabel = dateState === 'no_common_exam' ? '공통 시험일 없음'
    : dateState === 'checked_no_date'
    ? (publishedNoDateStatus(item.schedule_lookup) || '일정 공개 안됨')
    : calendarStatus || (dateState === 'unverified' ? '아직 확인 못함'
      : item.schedule_lookup?.status_label?.replaceAll('미확인', '확인 필요'));
  const nextDate = hasNextExam
    ? compactCardDateRange(item.next_exam_start, item.next_exam_end)
    : dateState === 'rolling' ? (statusLabel || '지역별 상시검정')
      : dateState === 'individual' ? (statusLabel || '개인별 응시')
        : dateState === 'no_common_exam' ? statusLabel
        : dateState === 'checked_no_date' || calendarStatus ? statusLabel : '아직 확인 못함';
  const noDateNote = preliminaryWindow ? '종목별 정확한 시험일 미공개, 최종 공고 확인'
    : hasNextExam ? ''
    : dateState === 'no_common_exam' ? '공식 출처에서 취득 요건 확인'
    : dateState === 'rolling' ? '공식 접수 화면에서 시험장별 날짜 확인'
    : dateState === 'individual' ? '기관 안내에서 응시 시점 확인'
    : dateState === 'checked_no_date' ? (publishedNoDateStatus(item.schedule_lookup)
      ? '공식 출처에서 시행 방식 확인' : '새 공고는 공식 출처에서 확인')
    : calendarStatus ? `${item.schedule_lookup.calendar_checked_period} 공식 달력 확인, 별도 접수 및 새 공고 확인 필요`
    : dateState === 'unverified' ? (lookupStatus === 'empty'
      ? '공식 API에 일정 없음, 다른 공고 추가 확인 필요'
      : lookupStatus === 'partial' ? '공식 API의 시험 날짜 추가 확인 필요'
        : lookupStatus === 'unavailable' ? '공식 API 조회 불가, 공식 공고 확인 필요'
          : '공식 시험 일정 추가 확인 필요')
    : '공식 공고 추가 확인 필요';
  const nextExamTitle = hasNextExam && !preliminaryWindow && item.next_exam_title
    ? `<span class="result-date-scope">${escapeHtml(item.next_exam_title)}</span>` : '';
  const openRegistration = refs.family.value === 'registration_open' ? item.open_registration : null;
  const openExamLabel = openRegistration?.phase && openRegistration.phase !== 'unspecified'
    ? `${phaseLabel(openRegistration.phase)} 시험일` : '시험일';
  const registrationSide = openRegistration
    ? `<span class="result-date-label">접수 마감일</span><span class="result-date">${escapeHtml(dateText(openRegistration.registration_end))}</span><span class="result-date-note">접수 ${escapeHtml(compactCardDateRange(openRegistration.registration_start, openRegistration.registration_end))}</span>${openRegistration.exam_start ? `<span class="result-date-scope">${escapeHtml(openExamLabel)} ${escapeHtml(dateText(openRegistration.exam_start))}</span>` : ''}`
    : '';
  return `<button type="button" class="result-card" data-id="${escapeMarkup(item.id)}">
    <span class="result-main">
      <span class="result-eyebrow"><span class="tag ${familyClass}">${familyName}</span>${openRegistration ? '<span class="tag registration-open">접수 중</span>' : ''}${categoryTag}${fieldTag}${ministryTag}</span>
      <span class="result-name">${escapeHtml(item.name)}</span>
      ${alias}
      ${managingBody}
      ${liveHint}
    </span>
    <span class="result-side">${registrationSide || `<span class="result-date-label">${nextLabel}${nextPhase}</span><span class="result-date${hasNextExam ? '' : ' unknown'}">${escapeHtml(nextDate)}</span>${noDateNote ? `<span class="result-date-note">${escapeHtml(noDateNote)}</span>` : ''}${nextExamTitle}`}</span>
  </button>`;
}

function emptyMarkup(title, message) {
  return `<div class="empty-state"><strong>${escapeHtml(title)}</strong><p>${escapeHtml(message)}</p></div>`;
}

function errorMarkup(message, kind) {
  return `<div class="error-state"><strong>목록을 불러오지 못했습니다.</strong><p>${escapeHtml(message)}</p><button type="button" class="retry-button" data-retry="${kind}">다시 시도</button></div>`;
}

function updatePagination(total, page, limit, prev, next, label) {
  const pages = Math.max(1, Math.ceil(total / limit));
  prev.disabled = page <= 1;
  next.disabled = page >= pages;
  label.textContent = `${countFormat.format(page)} / ${countFormat.format(pages)}`;
}

async function loadQualifications() {
  state.qualificationRequest?.abort();
  const controller = new AbortController();
  state.qualificationRequest = controller;
  refs.results.setAttribute('aria-busy', 'true');
  refs.resultsCount.textContent = '검색 결과를 불러오는 중입니다.';
  refs.results.innerHTML = '<div class="detail-loading">자료를 불러오는 중입니다.</div>';
  const params = new URLSearchParams({ page: state.qualificationPage, limit: 15 });
  const search = refs.search.value.trim();
  const openTab = refs.family.value === 'registration_open';
  refs.sortNote.textContent = openTab
    ? '한국 시간 기준, 저장된 공식 일정의 최근 접수 시작 순입니다. 오늘 마감은 맨 뒤이며 응시 자격과 마감 시각은 공식 출처에서 확인하세요.'
    : '접수, 시험, 발표일이 공개된 자격부터 표시합니다.';
  refs.sortNote.hidden = Boolean(search) && !openTab;
  if (search) params.set('q', search);
  if (refs.family.value) params.set('family', refs.family.value);
  try {
    const data = await getJson(`/api/qualifications?${params}`, controller.signal);
    if (controller !== state.qualificationRequest) return;
    const lastPage = Math.max(1, Math.ceil(data.total / data.limit));
    if (state.qualificationPage > lastPage) {
      state.qualificationPage = lastPage;
      syncLocation();
      return loadQualifications();
    }
    state.qualificationItems = new Map(data.items.map((item) => [item.id, item]));
    refs.resultsCount.textContent = openTab && !search
      ? `오늘 신청 가능 ${countFormat.format(data.total)}건`
      : search || refs.family.value ? `검색 결과 ${countFormat.format(data.total)}건` : '전체 자격 목록';
    refs.results.innerHTML = data.items.length
      ? data.items.map(resultMarkup).join('')
      : openTab
        ? emptyMarkup(search ? '접수 중인 자격에서 검색 결과가 없습니다.' : '오늘 접수 가능한 자격이 없습니다.',
          search ? '다른 이름이나 줄임말로 검색해 보세요.' : '새 접수 일정은 공식 공고에서 확인해 주세요.')
        : emptyMarkup('검색 결과가 없습니다.', '다른 이름이나 줄임말로 검색해 보세요.');
    updatePagination(data.total, data.page, data.limit, refs.prev, refs.next, refs.pageLabel);
    if (state.focusResultsAfterLoad) {
      refs.resultsCount.scrollIntoView({ block: 'start' });
      refs.resultsCount.focus({ preventScroll: true });
      state.focusResultsAfterLoad = false;
    }
  } catch (error) {
    if (error.name === 'AbortError') return;
    refs.resultsCount.textContent = '검색 오류';
    refs.results.innerHTML = errorMarkup(error.message, 'qualifications');
    refs.prev.disabled = true;
    refs.next.disabled = true;
    state.focusResultsAfterLoad = false;
  } finally {
    if (controller === state.qualificationRequest) refs.results.setAttribute('aria-busy', 'false');
  }
}

function eventIsPast(event) {
  const lastDate = event.exam_end || event.exam_start || event.registration_end;
  return Boolean(lastDate) && lastDate < todayKst();
}

function eventIsOngoing(event) {
  const today = todayKst();
  return Boolean(event.exam_start) && event.exam_start <= today
    && (event.exam_end || event.exam_start) >= today;
}

function eventSortDate(event) {
  return event.exam_start || event.registration_start || '9999-12-31';
}

function eventDisplayGroup(event) {
  const start = event.exam_start || event.registration_start;
  if (start && start > todayKst()) return 0;
  if (eventIsPast(event)) return 3;
  return start ? 1 : 2;
}

function eventMarkup(event) {
  const review = event.needs_review || event.quality_issue;
  const invalidRegistration = event.registration_start && event.registration_end
    && event.registration_end < event.registration_start;
  const invalidExam = event.exam_start && event.exam_end && event.exam_end < event.exam_start;
  const invalidResult = event.result_date && event.exam_start && event.result_date < event.exam_start;
  const past = eventIsPast(event);
  const publicExam = String(event.qualification_id || '').startsWith('PUBLIC:');
  const documentReview = event.source_id === 'kywa-2027-youth-worker-grade2-review'
    && event.exam_kind === '서류심사';
  const civilServicePsa = event.source_id === 'mpm-2027-civil-service-plan'
    && String(event.exam_kind || '').startsWith('공직적격성평가');
  const civilServiceExam = event.source_id === 'mpm-2027-civil-service-plan';
  const preliminaryWindow = event.schedule_year_basis === 'official_preannouncement_window'
    || (event.source_id === 'qnet-2027-professional-preannouncement'
      && event.phase_raw === '종목별 분산 시행기간');
  const phase = documentReview ? '서류심사'
    : preliminaryWindow ? '예정 기간'
    : (event.source_id === 'qnet-integrated-live' || publicExam) && event.phase_raw
    ? event.phase_raw : phaseLabel(event.phase);
  const title = event.exam_title || event.round_label || `${event.schedule_year || ''} ${phase === '시험' ? '' : `${phase} `}시험`;
  const source = link(event.source_url, '공식 출처');
  const forensicResults = event.source_id === 'forensic-2026-official-api-20261206'
    && event.result_date && event.result_date_end && event.result_date !== event.result_date_end;
  const resultDates = invalidResult ? '원본 날짜 확인 필요' : forensicResults
    ? `발표 ${dateText(event.result_date)}, 최종 ${dateText(event.result_date_end)}`
    : String(event.source_id || '').startsWith('moel-2027-')
    && event.result_date && event.result_date_end && event.result_date !== event.result_date_end
    ? `1차 ${dateText(event.result_date)}, 2차 ${dateText(event.result_date_end)}`
    : dateRange(event.result_date, event.result_date_end,
      missingEventDateLabel(event, 'result_date'));
  const resultLabel = forensicResults ? '결과'
    : event.source_id === 'tesat-general-2026-round110' ? '성적표 출력'
    : publicExam && (!civilServiceExam || civilServicePsa) ? '성적 발표' : '합격 발표';
  const onlineRegistration = registrationRawText(event.online_registration_raw);
  const inPersonRegistration = registrationRawText(event.in_person_registration_raw);
  const twoInterviewRegistrationWindows = event.source_id === 'moel-2027-other-grades-plan'
    && event.phase === 'practical_or_oral' && Boolean(onlineRegistration);
  const courseWindow = String(event.source_id || '').endsWith('course-exam-windows');
  const onlineHasExtraInfo = /[가-힣A-Za-z]/.test(onlineRegistration.replace(/\([월화수목금토일]\)/g, ''))
    || /\d{1,2}:\d{2}/.test(onlineRegistration);
  const showOnlineRegistration = onlineRegistration && !twoInterviewRegistrationWindows
    && (!event.registration_start || !event.registration_end || onlineHasExtraInfo);
  return `<article class="event-card${review ? ' review' : ''}${past ? ' past' : ''}">
    <div class="event-head"><div><strong>${escapeHtml(title)}</strong><small>${escapeHtml(event.schedule_year || event.exam_start?.slice(0, 4) || '연도 정보 없음')}, ${escapeHtml(event.qualification_name || '')}</small>${past ? '<small class="event-past-label">지난 일정</small>' : eventIsOngoing(event) ? '<small class="event-ongoing-label">진행 중</small>' : ''}</div><span class="tag ${review ? 'review' : publicExam ? 'certification' : 'technical'}">${review ? '확인 필요' : escapeHtml(phase)}</span></div>
    <dl class="event-dates">
      ${courseWindow && !event.registration_start ? '' : `<div><dt>${civilServicePsa ? 'PSAT 별도 접수' : '원서접수'}</dt><dd class="${event.registration_start && !invalidRegistration ? '' : 'unknown'}">${escapeHtml(invalidRegistration ? '원본 날짜 확인 필요' : twoInterviewRegistrationWindows ? onlineRegistration : dateRange(event.registration_start, event.registration_end, missingEventDateLabel(event, 'registration_start')))}</dd></div>`}
      <div><dt>${documentReview ? '서류심사' : preliminaryWindow ? '사전공고 시험 기간' : '시험'}</dt><dd class="${event.exam_start && !invalidExam ? '' : 'unknown'}">${escapeHtml(invalidExam ? '원본 날짜 확인 필요' : dateRange(event.exam_start, event.exam_end, missingEventDateLabel(event, 'exam_start')))}</dd></div>
      ${courseWindow && !event.result_date ? '' : `<div><dt>${resultLabel}</dt><dd class="${event.result_date && !invalidResult ? '' : 'unknown'}">${escapeHtml(resultDates)}</dd></div>`}
      ${event.round_label ? `<div><dt>회차, 지역</dt><dd>${escapeHtml(event.round_label)}</dd></div>` : ''}
      ${event.exam_start_time ? `<div><dt>시험 시각</dt><dd>${escapeHtml(event.exam_start_time)}</dd></div>` : ''}
      ${event.exam_location ? `<div><dt>시험장</dt><dd>${escapeHtml(event.exam_location)}</dd></div>` : ''}
      ${showOnlineRegistration ? `<div><dt>온라인 접수</dt><dd>${escapeHtml(onlineRegistration)}</dd></div>` : ''}
      ${inPersonRegistration ? `<div><dt>방문 접수</dt><dd>${escapeHtml(inPersonRegistration)}</dd></div>` : ''}
      ${String(event.source_record_id || '').startsWith('KFSI:fire-safety:') ? `<div><dt>공식 접수 ID</dt><dd>${escapeHtml(event.source_record_id.split(':').at(-1))}</dd></div>` : ''}
    </dl>
    ${review ? `<p class="source-note">${escapeHtml(event.quality_issue || '원본 날짜 확인 필요')}</p>` : ''}
    ${event.schedule_note ? `<p class="source-note">${escapeHtml(event.schedule_note)}</p>` : ''}
    ${source ? `<p class="source-note">${source}</p>` : ''}
  </article>`;
}

function sourceMarkup(source) {
  const title = source.title || source.provider || '공식 데이터 출처';
  const anchor = link(source.source_url, title);
  if (!anchor) return '';
  return `<li>${anchor}<small>${escapeHtml(source.provider || '')}</small></li>`;
}

function detailMarkup(data) {
  const q = data.qualification || {};
  const [familyName, familyClass] = familyInfo(q.family);
  const former = Array.isArray(data.former_names) ? data.former_names : [];
  const formerNotice = former.length
    ? `<div class="notice-card"><p><strong>이전 명칭</strong> ${former.map((item) => escapeHtml(item.name)).join(', ')}</p><p class="source-note">${link(former[0].source_url, 'Q-Net 명칭 변경 공고')}</p></div>` : '';
  const meta = [
    (q.qualification_category || q.grade) ? `<span class="meta-chip"><strong>${q.family === 'public_certification' ? '시험 구분' : '자격 구분'}</strong>${escapeHtml(q.qualification_category || q.grade)}</span>` : '',
    q.field_name ? `<span class="meta-chip"><strong>분야</strong>${escapeHtml(q.field_name)}</span>` : '',
    q.managing_body ? `<span class="meta-chip"><strong>${managingBodyLabel(q.family)}</strong>${escapeHtml(q.managing_body)}</span>` : '',
    q.ministry ? `<span class="meta-chip"><strong>${q.family === 'private' ? '주무부처' : '소관부처'}</strong>${escapeHtml(q.ministry)}</span>` : '',
    q.registration_number ? `<span class="meta-chip"><strong>등록번호</strong>${escapeHtml(q.registration_number)}</span>` : '',
    q.registered_on ? `<span class="meta-chip"><strong>민간자격 등록일</strong>${escapeHtml(dateText(q.registered_on))}</span>` : '',
  ].filter(Boolean).join('');

  const events = Array.isArray(data.exam_events) ? [...data.exam_events] : [];
  events.sort((a, b) => {
    const aGroup = eventDisplayGroup(a), bGroup = eventDisplayGroup(b);
    if (aGroup !== bGroup) return aGroup - bGroup;
    return aGroup === 3 ? eventSortDate(b).localeCompare(eventSortDate(a))
      : eventSortDate(a).localeCompare(eventSortDate(b));
  });
  const upcomingEvents = events.filter((event) => !eventIsPast(event));
  const shown = state.showAllEvents ? events : upcomingEvents.slice(0, 8);
  const lookup = scheduleLookupMarkup(q);
  const noNextExam = q.schedule_lookup?.status === 'empty' || !Boolean(q.next_exam_start || q.next_exam_end);
  const dateState = q.schedule_lookup?.date_state;
  const dateScope = q.next_exam_requested_grade ? `요청한 ${q.next_exam_requested_grade}급의` : '이 자격의';
  const noNextTitle = dateState === 'no_common_exam' ? '공통 시험일 없음'
    : dateState === 'rolling' ? (q.schedule_lookup?.status_label || '상시검정')
    : dateState === 'individual' ? (q.schedule_lookup?.status_label || '개인별 응시')
      : dateState === 'checked_no_date' ? (publishedNoDateStatus(q.schedule_lookup) || '일정 공개 안됨') : '아직 확인 못함';
  const noNextExplanation = dateState === 'no_common_exam'
    ? '공식 출처에서 교육, 수련, 경력 등 취득 요건을 확인해 주세요.'
    : dateState === 'rolling'
    ? '시험일은 지역과 시험장별로 다릅니다. 공식 접수 화면에서 예약 가능한 날짜를 확인해 주세요.'
    : dateState === 'individual'
      ? '공통 시험일 대신 과정 또는 개인별 응시 시점을 발급기관 안내에서 확인해 주세요.'
      : dateState === 'checked_no_date'
        ? `현재 확인한 공식 자료에 ${dateScope} 다음 확정 시험 날짜가 공개되지 않았습니다. 시험이 열리지 않는다는 뜻은 아닙니다.`
        : `${dateScope} 다음 시험 날짜를 공식 공고에서 아직 확인하지 못했습니다. 시험이 없다는 뜻은 아닙니다.`;
  const noNextNotice = noNextExam && (!lookup || q.schedule_lookup?.status === 'stored')
    ? `<div class="notice-card"><p><strong>${escapeHtml(noNextTitle)}</strong></p><p>${escapeHtml(noNextExplanation)}</p></div>` : '';
  const scheduleHeading = dateState === 'no_common_exam'
    ? '취득 절차' : `시험일정 <span class="section-count">${countFormat.format(events.length)}건</span>`;
  const scheduleCaveat = dateState === 'no_common_exam'
    ? '' : '<p class="source-note">시험 기간은 개별 시험장의 예약 가능 날짜와 다를 수 있습니다.</p>';
  const eventSection = events.length
    ? `${shown.length ? `<div class="event-list">${shown.map(eventMarkup).join('')}</div>` : ''}${state.showAllEvents || events.length > shown.length ? `<button type="button" class="more-button" data-show-events>${state.showAllEvents ? '주요 일정만 보기' : `전체 일정 ${countFormat.format(events.length)}건 보기`}</button>` : ''}`
    : lookup || noNextNotice ? '' : '<div class="notice-card"><p>아직 확인 못함. 시행기관의 공식 공고를 확인해 주세요.</p></div>';

  const issuance = Array.isArray(data.certificate_issuance) ? data.certificate_issuance : [];
  const issuanceSection = issuance.length
    ? `<section class="detail-section"><h3>자격증 발급</h3>${issuance.map((item) =>
      `<div class="detail-card"><p><strong>${escapeHtml(String(item.exam_year))}년 시험 자격증 발급 시작일</strong> ${escapeHtml(dateText(item.issue_start))}</p><p class="source-note">개인별 실제 발급일은 신청 절차에 따라 달라질 수 있습니다. ${link(item.source_record_url, '공식 공지')}</p></div>`
    ).join('')}</section>` : '';

  const sources = Array.isArray(data.sources) ? data.sources : [];
  const sourceList = sources.map(sourceMarkup).filter(Boolean).join('');
  const directSource = !sourceList && q.source_url ? `<li>${link(q.source_url, q.source_title || '공식 원본')}<small>${escapeHtml(q.source_provider || '')}</small></li>` : '';
  const privateStatusNotice = q.family === 'private'
    ? `<div class="notice-card"><p>${String(q.source_id || '').startsWith('pqi_current_')
      ? '등록 상태는 민간자격정보서비스의 현재 등록 목록과 대조했습니다. 시험 시행 여부와 일정은 관리기관의 공고를 확인해 주세요.'
      : '등록 상태는 반기 갱신 공개 원본 기준입니다. 최신 상태는 등록번호와 관리기관을 대조해 확인해 주세요.'} ${link(q.pqi_registration_url || 'https://www.pqi.or.kr/inf/qul/infQulList.do', q.pqi_registration_url ? 'PQI 등록 상세' : '민간자격 등록정보')}</p></div>` : '';

  const introSection = formerNotice || q.overview
    ? `<section class="detail-section"><h3>${q.family === 'public_certification' ? '시험 소개' : '자격 소개'}</h3>${formerNotice}${q.overview ? `<div class="detail-card"><p class="multiline">${escapeHtml(q.overview)}</p></div>` : ''}</section>` : '';
  return `<header class="detail-header"><span class="tag ${familyClass}">${familyName}</span><h2 id="detail-title">${escapeHtml(q.name || '자격 정보')}</h2>${q.managing_body ? `<p>${escapeHtml(q.managing_body)}</p>` : ''}<div class="detail-meta">${meta}</div></header>
    <section class="detail-section"><h3>${scheduleHeading}</h3>${lookup}${noNextNotice}${eventSection}${events.some((event) => String(event.source_record_id || '').startsWith('KFSI:fire-safety:')) ? '<p class="source-note">같은 날짜와 시험장이어도 공식 접수 ID가 다르면 별도 접수 회차입니다.</p>' : ''}${scheduleCaveat}</section>
    ${issuanceSection}
    ${introSection}
    <section class="detail-section"><h3>공식 출처</h3>${privateStatusNotice}<ul class="source-list">${sourceList || directSource || '<li>공식 출처 링크 확인 필요</li>'}</ul></section>`;
}

async function openDetail(id) {
  if (!id) return;
  if (refs.detailPanel.getAttribute('aria-hidden') === 'true') {
    state.previousFocus = document.activeElement;
  }
  state.detailId = id;
  syncLocation();
  state.showAllEvents = false;
  state.detailData = null;
  state.detailRequest?.abort();
  const controller = new AbortController();
  state.detailRequest = controller;
  refs.backdrop.hidden = false;
  refs.detailPanel.classList.add('open');
  refs.detailPanel.setAttribute('aria-hidden', 'false');
  setBackgroundInert(true);
  document.body.classList.add('detail-open');
  refs.detailContent.setAttribute('aria-busy', 'true');
  refs.detailContent.innerHTML = '<div class="detail-loading">자격 정보를 불러오는 중입니다.</div>';
  refs.detailPanel.focus();
  try {
    const searchQuery = refs.search.value.trim();
    const detailUrl = `/api/qualifications/${encodeURIComponent(id)}`
      + (searchQuery ? `?q=${encodeURIComponent(searchQuery)}` : '');
    const data = await getJson(detailUrl, controller.signal);
    if (controller !== state.detailRequest) return;
    state.detailData = data;
    refs.detailContent.innerHTML = detailMarkup(data);
    const original = state.qualificationItems.get(id);
    if (original && data.qualification) {
      const updated = { ...original, ...data.qualification };
      state.qualificationItems.set(id, updated);
      const card = [...refs.results.querySelectorAll('.result-card')]
        .find((item) => item.dataset.id === id);
      if (card) {
        const template = document.createElement('template');
        template.innerHTML = resultMarkup(updated);
        const replacement = template.content.firstElementChild;
        if (state.previousFocus === card) state.previousFocus = replacement;
        card.replaceWith(replacement);
      }
    }
  } catch (error) {
    if (error.name === 'AbortError') return;
    refs.detailContent.innerHTML = `<div class="error-state"><strong>상세 정보를 불러오지 못했습니다.</strong><p>${escapeHtml(error.message)}</p><button class="retry-button" type="button" data-detail-retry>다시 시도</button></div>`;
  } finally {
    if (controller === state.detailRequest) refs.detailContent.setAttribute('aria-busy', 'false');
  }
}

function closeDetail() {
  state.detailRequest?.abort();
  refs.detailPanel.classList.remove('open');
  refs.detailPanel.setAttribute('aria-hidden', 'true');
  refs.backdrop.hidden = true;
  setBackgroundInert(false);
  document.body.classList.remove('detail-open');
  state.detailId = null;
  syncLocation();
  if (state.previousFocus?.isConnected) state.previousFocus.focus();
  else refs.search.focus();
}

function debounce(callback, delay) {
  let timer;
  const debounced = () => { clearTimeout(timer); timer = setTimeout(callback, delay); };
  debounced.cancel = () => clearTimeout(timer);
  return debounced;
}

const delayedSearch = debounce(() => loadQualifications(), 280);
refs.quickSearch.addEventListener('click', (event) => {
  const button = event.target.closest('[data-query]');
  if (!button || !refs.quickSearch.contains(button)) return;
  delayedSearch.cancel();
  refs.search.value = button.dataset.query;
  refs.family.value = '';
  updateFamilyTabs();
  state.qualificationPage = 1;
  state.focusResultsAfterLoad = true;
  syncLocation('push');
  loadQualifications();
});
refs.searchForm.addEventListener('submit', (event) => {
  event.preventDefault();
  delayedSearch.cancel();
  state.qualificationPage = 1;
  syncLocation('push');
  loadQualifications();
});
refs.search.addEventListener('input', () => {
  state.qualificationPage = 1;
  syncLocation();
  delayedSearch();
});
refs.family.addEventListener('change', () => {
  updateFamilyTabs();
  delayedSearch.cancel();
  state.qualificationPage = 1;
  syncLocation('push');
  loadQualifications();
});
refs.familyTabs.addEventListener('click', (event) => {
  const tab = event.target.closest('[data-family]');
  if (!tab || !refs.familyTabs.contains(tab) || tab.dataset.family === refs.family.value) return;
  refs.family.value = tab.dataset.family;
  refs.family.dispatchEvent(new Event('change', { bubbles: true }));
});
refs.prev.addEventListener('click', () => {
  if (state.qualificationPage > 1) {
    state.qualificationPage--;
    state.focusResultsAfterLoad = true;
    syncLocation('push');
    loadQualifications();
  }
});
refs.next.addEventListener('click', () => {
  state.qualificationPage++;
  state.focusResultsAfterLoad = true;
  syncLocation('push');
  loadQualifications();
});
refs.results.addEventListener('click', (event) => {
  const retry = event.target.closest('[data-retry="qualifications"]');
  if (retry) return loadQualifications();
  const card = event.target.closest('[data-id]');
  if (card) openDetail(card.dataset.id);
});

refs.detailClose.addEventListener('click', closeDetail);
refs.backdrop.addEventListener('click', closeDetail);
refs.detailContent.addEventListener('click', (event) => {
  const related = event.target.closest('[data-related-qualification]');
  if (related) return openDetail(related.dataset.relatedQualification);
  if (event.target.closest('[data-detail-retry]') && state.detailId) return openDetail(state.detailId);
  if (event.target.closest('[data-show-events]') && state.detailData) {
    state.showAllEvents = !state.showAllEvents;
    const scrollTop = refs.detailContent.scrollTop;
    refs.detailContent.innerHTML = detailMarkup(state.detailData);
    refs.detailContent.scrollTop = scrollTop;
  }
});
document.addEventListener('keydown', (event) => {
  if (refs.detailPanel.getAttribute('aria-hidden') === 'true') return;
  if (event.key === 'Escape') return closeDetail();
  if (event.key !== 'Tab') return;
  const focusable = [...refs.detailPanel.querySelectorAll('a[href],button:not([disabled]),[tabindex="0"]')]
    .filter((element) => element.getClientRects().length);
  if (!focusable.length) return;
  const first = focusable[0], last = focusable[focusable.length - 1];
  if (!focusable.includes(document.activeElement)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  } else if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
});

window.addEventListener('popstate', () => {
  delayedSearch.cancel();
  const detailId = restoreLocation();
  if (detailId && detailId !== state.detailId) openDetail(detailId);
  else if (!detailId && state.detailId) closeDetail();
  loadQualifications();
});

const initialDetailId = restoreLocation();
loadStats();
loadQualifications();
if (initialDetailId) openDetail(initialDetailId);
