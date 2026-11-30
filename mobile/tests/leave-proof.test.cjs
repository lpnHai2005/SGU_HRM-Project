const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const source = fs.readFileSync(path.join(__dirname, '../src/services/leave-proof.ts'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
function service(os, request, FileClass = File) {
  const exports = {};
  vm.runInNewContext(code, {
    exports,
    FormData,
    require: name => ({
      'expo-file-system': { File: FileClass },
      'react-native': { Platform: { OS: os } },
      './attendance': { request },
    })[name],
  });
  return exports;
}

test('leave proof accepts JPG and PDF and enforces their respective limits', () => {
  const { validateLeaveProof } = service('web');
  assert.doesNotThrow(() => validateLeaveProof({ name: 'IMG.JPG', size: 2 * 1024 * 1024 }));
  assert.throws(() => validateLeaveProof({ name: 'proof.pdf', size: 1024 * 1024 + 1 }), /tối đa 1 MB/);
  assert.throws(() => validateLeaveProof({ name: 'proof.html', size: 20 }), /Chọn tệp/);
  assert.throws(() => validateLeaveProof({ name: 'proof.pdf', size: 0 }), /đang trống/);
});

test('web and native each send the selected file to the existing upload endpoint', async () => {
  const file = new File(['%PDF-1.4'], 'proof.pdf', { type: 'application/pdf' });
  const request = async (url, token, body, form) => {
    assert.equal(url, '/leaves/upload-proof');
    assert.equal(token, 'session-token');
    assert.equal(body, undefined);
    const part = form.get('file');
    assert.equal(part.name, file.name);
    assert.equal(await part.text(), await file.text());
    return { proof_url: 'https://files.example/proof.pdf' };
  };
  const asset = { name: 'proof.pdf', uri: 'file:///cache/proof.pdf', file };
  const nativeFile = class {
    constructor(uri) {
      assert.equal(uri, asset.uri);
      return file;
    }
  };
  assert.equal(await service('web', request).uploadLeaveProof('session-token', asset), 'https://files.example/proof.pdf');
  assert.equal(await service('android', request, nativeFile).uploadLeaveProof('session-token', { ...asset, file: undefined }), 'https://files.example/proof.pdf');
});
