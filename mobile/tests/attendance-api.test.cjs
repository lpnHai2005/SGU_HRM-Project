const { test } = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../src/services/attendance.ts'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
function client(fetch, url = 'https://test.local/api/v1', os = 'web', isDevice = true) {
  const exports = {};
  vm.runInNewContext(source, { exports, require: name => name === 'react-native' ? { Platform: { OS: os } } : { isDevice }, process: { env: { EXPO_PUBLIC_API_URL: url, EXPO_PUBLIC_ANDROID_API_URL: 'http://10.0.2.2:8000/api/v1' } }, fetch, AbortController, setTimeout, clearTimeout, Intl, Date });
  return exports;
}
function response(status, data, retry = null) { return { ok: status < 400, status, headers: { get: () => retry }, json: async () => data }; }
test('Vietnam calendar date crosses midnight independently of the device time zone', () => {
  const { vietnamDate } = client(null);
  assert.equal(vietnamDate(Date.parse('2026-11-30T16:59:59Z')), '2026-11-30');
  assert.equal(vietnamDate(Date.parse('2026-11-30T17:00:00Z')), '2026-12-01');
});
test('emulator uses host alias; real devices keep configured URL', () => {
  assert.equal(client(null, 'https://api.example/api/v1', 'android', false).baseUrl, 'http://10.0.2.2:8000/api/v1');
  assert.equal(client(null, 'https://api.example/api/v1', 'android', true).baseUrl, 'https://api.example/api/v1');
});
test('HTTP service failure is not a Wi-Fi requirement', async () => {
  const api = client(async () => response(502, {}));
  await assert.rejects(api.request('/mobile-attendance/photo'), e => e.status === 502 && e.message.includes('502') && !e.message.includes('Wi-Fi'));
});
test('authenticated history uses GET and Bearer', async () => {
  const api = client(async (url, options) => {
    assert.equal(url, 'https://test.local/api/v1/attendances/my-history?period=2026-10');
    assert.equal(options.method, 'GET'); assert.equal(options.headers.Authorization, 'Bearer secret');
    return response(200, []);
  });
  assert.equal((await api.request('/attendances/my-history?period=2026-10', 'secret')).length, 0);
});
test('check-in sends request id unchanged for retry', async () => {
  const body = { request_id: 'same-id', shift_id: 2 };
  const api = client(async (_, options) => { assert.equal(options.method, 'POST'); assert.equal(options.body, JSON.stringify(body)); return response(201, { attendance_id: 4 }); });
  assert.equal((await api.request('/mobile-attendance/check-in', 'token', body)).attendance_id, 4);
});
test('429 preserves server cooldown', async () => {
  const api = client(async () => response(429, { detail: 'Chờ' }, '59'));
  await assert.rejects(api.request('/mobile-attendance/check-in', 'token', {}), e => e.status === 429 && e.retryAfter === 59);
});
test('401 remains distinguishable for logout', async () => {
  const api = client(async () => response(401, { detail: 'Hết hạn' }));
  await assert.rejects(api.request('/attendances/today-status', 'expired'), e => e.status === 401);
});
test('upload lets fetch set multipart boundary', async () => {
  const form = {};
  const api = client(async (_, options) => { assert.equal(options.body, form); assert.equal(options.headers['Content-Type'], undefined); return response(200, {}); });
  await api.request('/mobile-attendance/photo', 'token', undefined, form);
});
test('network failure is not converted to empty history', async () => {
  const api = client(async () => { throw new Error('network down'); });
  await assert.rejects(api.request('/attendances/my-history'), /Không kết nối/);
});
test('missing API configuration fails without sending request', async () => {
  const api = client(() => assert.fail('must not fetch'), '');
  await assert.rejects(api.request('/auth/login'), /EXPO_PUBLIC_API_URL/);
});
test('structured validation errors produce readable message', async () => {
  const api = client(async () => response(422, { detail: [{ loc: ['latitude'], msg: 'invalid' }] }));
  await assert.rejects(api.request('/mobile-attendance/check-in', 'token', {}), e => e.status === 422 && typeof e.message === 'string');
});
test('OT requests preserve the idempotency key and actionable API message', async () => {
  const api = client(async (_, options) => {
    assert.equal(options.headers['Idempotency-Key'], 'same-attempt-id');
    assert.equal(options.headers.Authorization, 'Bearer token');
    return response(409, { detail: { code: 'OVERTIME_EXCEPTION_REVIEW_REQUIRED', message: 'Ca OT đã bắt đầu.' } });
  });
  await assert.rejects(api.request('/overtime-requests', 'token', {}, undefined, undefined, {
    'Idempotency-Key': 'same-attempt-id',
  }), e => e.status === 409 && e.message === 'Ca OT đã bắt đầu.');
});
