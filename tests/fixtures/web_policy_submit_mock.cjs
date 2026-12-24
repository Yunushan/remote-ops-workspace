const fs = require('node:fs');
const vm = require('node:vm');
// Keep source, completion and progress separate so the parent can diagnose
// where execution stopped without accepting an unobserved completion.
const [appPath, scenario, outputPath, nonce, progressPath, probe] = process.argv.slice(2);
const marks = [];
const started = process.hrtime.bigint();
const renameWait = new Int32Array(new SharedArrayBuffer(4));
function milestone(stage) {
  marks.push({stage, elapsed_ms: Number((process.hrtime.bigint() - started) / 1000000n)});
  const temp = progressPath + '.tmp';
  fs.writeFileSync(temp, JSON.stringify(marks));
  // The exit callback also publishes progress and must finish synchronously.
  for (let retries = 0; ; retries += 1) {
    try {
      fs.renameSync(temp, progressPath);
      return;
    } catch (error) {
      if (process.platform !== 'win32' || error.code !== 'EPERM' || retries === 10) {
        throw error;
      }
      Atomics.wait(renameWait, 0, 0, 10);
    }
  }
}
milestone('harness-start');
process.once('exit', () => milestone('exit-event'));
const records = new Map();
const listeners = {};
const harnessForm = {
  dataset: {},
  addEventListener: (name, callback) => { listeners[name] = callback; },
  reset: () => {},
};
const inertElement = () => ({
  appendChild: () => {},
  replaceChildren: () => {},
  style: {},
  dataset: {},
  textContent: '',
  innerHTML: '',
  className: '',
});
const elements = {
  '#profiles': inertElement(),
  '#profile-form': harnessForm,
  '#terminal-grid': inertElement(),
  '#feature-tags': inertElement(),
};
const harnessSetTimeout = scenario === 'pending'
  ? callback => {
      // Browser timers cannot run inside the current script. Settle the
      // timeout after the pending-policy submit, without a real timer handle.
      queueMicrotask(callback);
      return {};
    }
  : setTimeout;
const harnessClearTimeout = scenario === 'pending' ? () => {} : clearTimeout;
const harnessDocument = {
  querySelector: selector => elements[selector],
  querySelectorAll: () => [],
  createElement: inertElement,
  documentElement: {dataset: {}},
};
const sessionStorage = {
  getItem: key => records.get(key) ?? null,
  setItem: (key, value) => records.set(key, String(value)),
  removeItem: key => records.delete(key),
};
const FormData = function () {
  return {entries: () => [
    ['name', 'edge'],
    ['protocol', 'ssh'],
    ['target', 'edge.example.invalid'],
  ][Symbol.iterator]()};
};
// The browser script gets only its mocked browser APIs. Do not overwrite Node's
// globals or load this classic script through Node's CommonJS module loader.
const browser = {
  document: harnessDocument,
  navigator: {},
  sessionStorage,
  FormData,
  setTimeout: harnessSetTimeout,
  clearTimeout: harnessClearTimeout,
};
const validPolicy = {
  active: true,
  allow_user_profiles: true,
  has_restricted_locks: scenario === 'restricted',
  locked_settings: [],
};
let fetchResult;
if (scenario === 'pending') {
  fetchResult = new Promise(() => {});
  browser.fetch = () => fetchResult;
} else if (scenario === 'reject') {
  fetchResult = Promise.reject(new Error('offline'));
  browser.fetch = () => fetchResult;
} else {
  const body = scenario === 'malformed' ? {active: false} : validPolicy;
  fetchResult = Promise.resolve({ok: true, json: async () => body});
  browser.fetch = () => fetchResult;
}
milestone('require-enter');
try {
  vm.runInNewContext(fs.readFileSync(appPath, 'utf8'), browser, {
    filename: appPath,
    // Only the deliberate infinite loop needs a short CPU budget.
    timeout: probe === '--stall-probe' ? 250 : 5000,
  });
} catch (error) {
  if (error.code !== 'ERR_SCRIPT_EXECUTION_TIMEOUT') throw error;
  // A VM timeout can leave Node in uncaught-exception shutdown on Windows.
  // Record only its code, then fail without publishing a completion record.
  fs.writeSync(2, error.code + '\n');
  process.exit(1);
}
milestone('require-return');
const finish = () => {
  milestone('submit-enter');
  listeners.submit({preventDefault: () => {}});
  milestone('submit-return');
  const saved = JSON.parse(
    records.get('remote-ops-workspace-demo-profiles') || '[]',
  );
  const output = JSON.stringify({
    complete: true, scenario, nonce,
    saved: saved.length,
    blocked: harnessForm.dataset.enterprisePolicyBlocked || '',
  });
  milestone('result-write-enter');
  fs.writeFileSync(outputPath + '.tmp', output);
  fs.renameSync(outputPath + '.tmp', outputPath);
  milestone('result-published');
  milestone('exit-requested');
  // Let handled policy promises settle and the event loop finish naturally.
  // The parent still requires an observed zero exit within its original limit.
  process.exitCode = 0;
};
// The pending case intentionally submits before policy loading completes, so
// finish it synchronously. All other scenarios allow policy-loading promises
// to settle before submitting.
if (scenario === 'pending') {
  finish();
} else {
  setImmediate(finish);
}
