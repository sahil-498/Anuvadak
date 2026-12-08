// Run the actual portal client against a controlled DOM/fetch. No browser or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[2], 'utf8');

function counterUsesPortalColors() {
  const input = {value: 'Library', addEventListener(_name, cb) {this.onInput = cb;}};
  const counter = {style: {}, textContent: ''};
  vm.runInNewContext(source, {document: {
    getElementById(id) {return id === 'prompt-input' ? input : id === 'char-counter' ? counter : null;},
    querySelectorAll() {return [];},
    addEventListener(_name, cb) {cb();},
  }});
  input.onInput();
  assert.equal(counter.style.color, 'var(--af-muted)');
  input.value = 'x'.repeat(8001);
  input.onInput();
  assert.equal(counter.style.color, 'var(--af-danger)');
}

function unsavedDraftBlocksBuild() {
  const listeners = {};
  const editor = {value: 'rejected edit', addEventListener(name, cb) {listeners[name] = cb;}};
  const button = {querySelector() {return null;}, setAttribute() {}};
  const form = {id: 'build-form', dataset: {}, addEventListener(name, cb) {listeners[name] = cb;}};
  const notice = {};
  const elements = {
    'build-form': form, 'build-btn': button, 'spec-json': editor, 'unsaved-spec-notice': notice,
    'portal-screen-data': {textContent: JSON.stringify({can_build: true, saved_editor: 'saved'})},
  };
  vm.runInNewContext(source, {document: {
    getElementById(id) {return elements[id];},
    querySelectorAll() {return [];},
    addEventListener(name, cb) {cb();},
  }});
  assert.equal(button.disabled, true);
  assert.equal(notice.hidden, false);
  editor.value = 'saved';
  listeners.input();
  assert.equal(button.disabled, false);
  assert.equal(notice.hidden, true);
  editor.value = 'another edit';
  listeners.input();
  assert.equal(button.disabled, true);
  return listeners.submit({preventDefault() {}});
}

async function scenario({ok = false, payload = {}, expected, networkFailure = false,
                         status = ok ? 200 : 500, redirected = false, mode = 'build'}) {
  const elements = new Map();
  const authFailure = status === 401 || status === 403 || redirected;
  const shouldSucceed = ok && payload && payload.success && !networkFailure && !authFailure;
  const queued = shouldSucceed && /^\/jobs\/[1-9]\d*\/$/.test(payload.job_url || '');
  let checkedHttpResult = false;
  let navigation = null;
  let requests = 0;
  function element(id) {
    if (!elements.has(id)) {
      const style = new Proxy({}, {set(target, key, value) {
        if (id === 'panel-success' && key === 'display' && value === 'flex') {
          assert(mode === 'build' && checkedHttpResult && payload.success, 'Success shown without a checked build result');
        }
        target[key] = value; return true;
      }});
      elements.set(id, {id, style, dataset: {}, action: mode === 'build' ? '/drafts/1/build/' : '/generate/',
        listeners: {}, textContent: '', value: id === 'prompt-locale' ? 'en' : 'Library',
        classList: {add(...names) {assert(!names.includes('completed'), 'Invented stage completion');}, remove() {}},
        addEventListener(name, callback) {this.listeners[name] = callback;},
        querySelector(name) {return element(id + name);}});
    }
    return elements.get(id);
  }
  let resolveFetch, rejectFetch;
  vm.runInNewContext(source, {
    document: {
      getElementById(id) {if (id === 'generator-form' && mode === 'build') return null; return element(id);},
      querySelectorAll: () => [], querySelector: () => ({value: 'forest'}),
      addEventListener(name, callback) {assert.equal(name, 'DOMContentLoaded'); callback();},
    },
    window: {location: {assign(url) {navigation = url;}}},
    FormData: class {get(key) {return key === 'revision' ? '1' : key === 'preparation_key' ? 'a'.repeat(32) : key === 'sensitive_data' ? 'yes' : 'test-csrf';}},
    fetch: (url, options) => {
      requests += 1;
      assert.equal(url, mode === 'build' ? '/drafts/1/build/' : '/generate/');
      assert.equal(options.method, 'POST');
      assert.equal(options.headers['X-CSRFToken'], 'test-csrf');
      if (mode === 'prepare') assert.equal(options.headers['Idempotency-Key'], 'a'.repeat(32));
      assert.deepEqual(JSON.parse(options.body), mode === 'build' ? {revision: '1'} : {prompt: 'Library', theme: 'forest', locale: 'en', sensitive_data: true});
      return new Promise((resolve, reject) => {resolveFetch = resolve; rejectFetch = reject;});
    },
    setInterval() {throw new Error('Timer-driven progress is forbidden');}, clearInterval() {},
  });
  const form = element(mode === 'build' ? 'build-form' : 'generator-form');
  const button = element(mode === 'build' ? 'build-btn' : 'generate-btn');
  const submission = form.listeners.submit({preventDefault() {}});
  await Promise.resolve();
  assert.equal(form.dataset.state, 'busy');
  assert.equal(element('panel-loading').style.display, 'flex');
  assert.equal(element('panel-success').style.display, 'none');
  assert.equal(button.disabled, true);
  if (networkFailure) rejectFetch(new Error('SYNTHETIC_INTERNAL_MARKER'));
  else resolveFetch({status, redirected, get ok() {checkedHttpResult = true; return ok;},
    json: async () => {
      assert(!authFailure, 'Authentication responses must be handled before parsing possible HTML');
      return payload;
    }});
  await submission;
  assert.equal(form.dataset.state, queued ? 'queued' : 'error');
  assert.equal(element('panel-loading').style.display, queued ? 'flex' : 'none');
  assert.equal(button.disabled, false);
  assert.equal(requests, 1, 'Preparing must never automatically invoke building');
  if (!queued) {
    assert.equal(element('panel-success').style.display, 'none');
    assert(!element('error-banner').textContent.includes('SYNTHETIC_INTERNAL_MARKER'));
  }
  assert.equal(navigation, queued ? payload.job_url : null);
  assert.equal(element('auth-login-link').hidden, !authFailure);
  if (authFailure) {
    assert.match(element('error-banner').textContent, /session.*expired/i);
    assert.match(element('error-banner').textContent, /log in/i);
    if (status === 403) assert.match(element('error-banner').textContent, /Reload/);
  }
}

(async () => {
  counterUsesPortalColors();
  await unsavedDraftBlocksBuild();
  await scenario({mode: 'build', ok: true, payload: {success: true, job_url: '/jobs/1/'}});
  await scenario({mode: 'prepare', ok: true, payload: {success: true, job_url: '/jobs/2/'}});
  await scenario({mode: 'build', ok: true, payload: {success: true}});
  await scenario({mode: 'build', ok: true, payload: {success: true, job_url: 'https://example.org/escape'}});
  await scenario({payload: {success: false, error: 'Safe failure'}});
  await scenario({ok: true, payload: {success: false, error: 'Safe failure'}});
  await scenario({networkFailure: true});
  await scenario({status: 401, payload: {success: false, error_code: 'AUTHENTICATION_REQUIRED'}});
  await scenario({status: 403, payload: null});
  await scenario({ok: true, redirected: true});
  await scenario({mode: 'prepare', ok: true, payload: {success: true, job_url: '/jobs/1/'}});
  await scenario({mode: 'prepare', ok: true, payload: {success: true}});
  await scenario({mode: 'prepare', ok: true, payload: {success: true, job_url: 'https://example.org/escape'}});
  await scenario({mode: 'prepare', status: 401});
  await scenario({mode: 'prepare', status: 403, payload: null});
  await scenario({mode: 'prepare', ok: true, redirected: true});
  await scenario({mode: 'prepare', networkFailure: true});
  process.stdout.write(JSON.stringify({scenarios: 18}));
})().catch(error => {process.stderr.write(error.stack); process.exitCode = 1;});
