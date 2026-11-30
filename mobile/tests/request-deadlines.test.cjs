const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const ts = require('typescript');

function loadService(name) {
  const source = fs.readFileSync(path.join(__dirname, '../src/services', `${name}.ts`), 'utf8');
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } });
  const exports = {};
  vm.runInNewContext(outputText, { exports, require: () => ({}) });
  return exports;
}

const { isOverdueLeave } = loadService('leaves');
const { isOverdueOvertime } = loadService('overtime');

test('only an undecided leave is overdue, starting the day after it ends', () => {
  const today = '2026-11-30';
  for (const status of ['PENDING', 'STORE_APPROVED']) {
    assert.equal(isOverdueLeave({ status, end_date: '2026-11-29' }, today), true);
    assert.equal(isOverdueLeave({ status, end_date: '2026-11-30' }, today), false);
    assert.equal(isOverdueLeave({ status, end_date: '2026-12-01' }, today), false);
  }
  for (const status of ['HR_APPROVED', 'REJECTED', 'CANCELLED']) {
    assert.equal(isOverdueLeave({ status, end_date: '2026-11-29' }, today), false);
  }
});

test('pending OT becomes overdue at its start instant and honors the server flag', () => {
  const starts_at = '2026-11-30T20:00:00+07:00';
  const start = Date.parse(starts_at);
  for (const status of ['PENDING_EMPLOYEE_CONFIRMATION', 'PENDING_HR']) {
    assert.equal(isOverdueOvertime({ status, starts_at }, start - 1), false);
    assert.equal(isOverdueOvertime({ status, starts_at, is_overdue: false }, start), true);
    assert.equal(isOverdueOvertime({ status, starts_at, is_overdue: true }, start - 1), true);
  }
  for (const status of ['DRAFT', 'APPROVED', 'EMPLOYEE_DECLINED', 'REJECTED', 'CANCELLED']) {
    assert.equal(isOverdueOvertime({ status, starts_at }, start + 1), false);
  }
});
