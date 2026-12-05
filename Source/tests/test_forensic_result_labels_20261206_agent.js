'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const app = fs.readFileSync(path.join(__dirname, '..', 'web', 'public', 'app.js'), 'utf8');
const prefix = app.split('const delayedSearch =')[0];
const context = { document: { querySelector: () => ({ value: '' }) }, URL, Intl, Date };
vm.createContext(context);
vm.runInContext(prefix + '\nthis.renderEvent = eventMarkup;', context);

const base = {
  qualification_id: 'P:2011-0185',
  qualification_name: '디지털포렌식전문가',
  exam_title: '2026년 제27회 디지털포렌식 전문가 2급 실기',
  schedule_year: '2026',
  phase: 'practical',
  exam_start: '2026-11-21',
  exam_end: '2026-11-21',
  result_date: '2026-12-11',
  result_date_end: '2026-12-18',
  source_url: 'https://exam.forensickorea.org/web/exam/schedule.do',
};

const forensic = context.renderEvent({
  ...base, source_id: 'forensic-2026-official-api-20261206',
});
assert.match(forensic, /<dt>결과<\/dt><dd[^>]*>발표 2026\.12\.11, 최종 2026\.12\.18<\/dd>/);
assert.doesNotMatch(forensic, /2026\.12\.11 ~ 2026\.12\.18/);

const ordinary = context.renderEvent({ ...base, source_id: 'other-official-calendar' });
assert.match(ordinary, /<dt>합격 발표<\/dt><dd[^>]*>2026\.12\.11 ~ 2026\.12\.18<\/dd>/);
assert.doesNotMatch(ordinary, /최종 2026\.12\.18/);

const moel = context.renderEvent({ ...base, source_id: 'moel-2027-other-grades-plan' });
assert.match(moel, /1차 2026\.12\.11, 2차 2026\.12\.18/);

console.log('Forensics result labels: 3 UI cases passed');
