'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const app = fs.readFileSync(path.join(__dirname, '..', 'web', 'public', 'app.js'), 'utf8');
const prefix = app.split('const delayedSearch =')[0];
const context = { document: { querySelector: () => ({ value: '' }) }, URL, Intl, Date };
vm.createContext(context);
vm.runInContext(prefix + '\nthis.ui = { resultMarkup, scheduleLookupMarkup };', context);

const lookup = {
  status: 'unsupported', date_state: 'unverified', source_kind: 'issuer_calendar',
  status_label: '확인한 달력에 시험일 없음',
  calendar_checked_period: '2026년 12월부터 2027년 4월까지',
  reason: '공식 달력에 시험 항목이 없습니다. 별도 접수 경로는 확인하지 못했습니다.',
  source_url: 'http://www.icba.co.kr/default/mp3/mp3_sub2.php?sub=02',
};
const item = {
  id: 'P:2021-004248', name: '커피바리스타', family: 'private',
  managing_body: '주식회사 국제커피바리스타협회', schedule_lookup: lookup,
};
const card = context.ui.resultMarkup(item);
const detail = context.ui.scheduleLookupMarkup(item);
assert.match(card, /확인한 달력에 시험일 없음/);
assert.match(card, /2026년 12월부터 2027년 4월까지 공식 달력 확인/);
assert.match(detail, /확인한 달력에 시험일 없음/);
assert.match(detail, /별도 접수 경로는 확인하지 못했습니다/);
assert.doesNotMatch(card + detail, /일정 공개 안됨/);

const unchecked = { ...item, schedule_lookup: { ...lookup, calendar_checked_period: null } };
assert.match(context.ui.resultMarkup(unchecked), /아직 확인 못함/);
assert.doesNotMatch(context.ui.resultMarkup(unchecked), /확인한 달력에 시험일 없음/);
console.log('ICBA bounded calendar status: 2 UI cases passed');
