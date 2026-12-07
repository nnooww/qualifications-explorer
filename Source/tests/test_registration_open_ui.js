'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'web', 'public', 'index.html'), 'utf8');
const script = fs.readFileSync(path.join(root, 'web', 'public', 'app.js'), 'utf8');
const family = { value: 'registration_open' };
const context = {
  document: { querySelector: (selector) => selector === '#family-select' ? family : { value: '' } },
  URL, Intl, Date,
};
vm.createContext(context);
vm.runInContext(script.split('const delayedSearch =')[0] + '\nthis.renderCard = resultMarkup;', context);

assert.match(html, /data-family="registration_open"[^>]*>오늘 신청 가능<\/button>/);
assert.match(script, /validFamilies = new Set\([^\n]*'registration_open'/);

const item = {
  id: 'NT:sample', name: '예시기능사', family: 'national_technical',
  next_exam_start: '2027-01-10', next_exam_phase: 'written',
  open_registration: {
    registration_start: '2026-12-01', registration_end: '2026-12-07',
    exam_start: '2027-01-10', phase: 'written',
    source_url: 'https://example.org/notice',
  },
};
const openCard = context.renderCard(item);
assert.match(openCard, /국가기술자격/);
assert.match(openCard, /접수 중/);
assert.match(openCard, /<span class="result-date-label">접수 마감일<\/span>/);
assert.match(openCard, /2026\.12\.07/);
assert.match(openCard, /접수 2026\.12\.01 ~ 12\.07/);
assert.match(openCard, /필기 시험일 2027\.01\.10/);

family.value = 'national_technical';
const ordinaryCard = context.renderCard(item);
assert.doesNotMatch(ordinaryCard, /접수 중|접수 마감일/);
assert.match(ordinaryCard, /다음 시험 기간/);
assert.doesNotMatch(html, /id="sort-note"/);
assert.doesNotMatch(script, /refs\.sortNote/);

console.log('Registration open tab/card UI: 2 rendering cases passed');
