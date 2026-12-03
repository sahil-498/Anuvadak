const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[2], 'utf8');
async function scenario(replies, expected, expectedNext) {
  const elements = Object.fromEntries(['job-status', 'job-message', 'job-next'].map(id => [id, {textContent: '', href: ''}]));
  const timers = [];
  const indicator = {dataset: {state: 'queued'}};
  const section = {dataset: {statusUrl: '/api/jobs/1/'}, querySelector: () => indicator};
  let calls = 0;
  vm.runInNewContext(source, {
    document: {querySelector() {return section;}, getElementById(id) {return elements[id];},
      addEventListener(_name, cb) {cb();}},
    fetch: async () => {
      const item = replies[calls++];
      if (item === 'network') throw new Error('sensitive internal failure');
      if (item === 'auth') return {status: 401, ok: false};
      if (item === 'missing') return {status: 404, ok: false};
      return {status: 200, ok: true, json: async () => item};
    },
    setTimeout(cb, delay) {assert(delay >= 1000 && delay <= 10000); timers.push(cb);},
  });
  for (let i = 0; i < 20; i++) {
    await new Promise(resolve => setImmediate(resolve));
    if (i === 0) {
      assert.equal(section.dataset.initialPending, 'false', 'first settled response removes loading even when polling retries');
      if (replies[0] === 'network') { assert.equal(section.dataset.connection, 'reconnecting'); assert.match(elements['job-message'].textContent, /Reconnecting/); assert.notEqual(section.dataset.jobState, 'failed'); }
    }
    if (!timers.length) break;
    timers.shift()();
  }
  assert.equal(section.dataset.initialPending, 'false', 'first settled request must end skeleton state');
  assert.equal(elements['job-status'].textContent, expected);
  if (expected) { assert.equal(indicator.dataset.state, expected.toLowerCase()); assert.equal(section.dataset.jobState, expected.toLowerCase()); assert.equal(section.dataset.connection, 'connected'); }
  assert.equal(elements['job-next'].href, expectedNext || '');
  assert(!elements['job-message'].textContent.includes('sensitive'));
  assert.equal(timers.length, 0);
  return calls;
}
(async () => {
  assert.equal(await scenario([{status:'queued'}, {status:'running'}, {status:'succeeded',operation:'build',next_url:'/builds/5/'}], 'Succeeded', '/builds/5/'), 3);
  assert.equal(await scenario([{status:'interrupted',message:'Recovery required'}], 'Interrupted'), 1);
  assert.equal(await scenario(['auth'], '', '/accounts/login/?next=/history/'), 1);
  assert.equal(await scenario(['network', {status:'running'}, {status:'succeeded',operation:'prepare',next_url:'/drafts/5/'}], 'Succeeded', '/drafts/5/'), 3);
  assert.equal(await scenario(['missing'], ''), 1);
  assert.equal(await scenario([{status:'failed',message:'Work failed'}], 'Failed'), 1);
  assert.equal(await scenario(['network','network','network','network'], ''), 4);
  assert.equal(await scenario([{},'network','network','network'], ''), 4);
})().catch(err => {process.stderr.write(String(err)); process.exitCode = 1;});
