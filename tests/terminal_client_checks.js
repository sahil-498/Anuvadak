const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const elements = {};
for (const id of ['sql-form', 'sql-terminal-output', 'sql-confirmation', 'sql-input', 'sql-confirm', 'sql-cancel']) {
  elements[id] = { hidden: id === 'sql-confirmation', value: '', listeners: {},
    addEventListener(event, callback) { this.listeners[event] = callback; },
    appendChild() {} };
}
elements['sql-form'].action = '/sql/query/';
let response;
const requests = [];
const document = {
  getElementById: id => elements[id],
  createElement: () => ({}),
  addEventListener: (_, callback) => callback(),
};
const context = { document, FormData: class { get() { return 'test-csrf'; } },
  fetch: async (_, options) => { requests.push(JSON.parse(options.body));
    if (response instanceof Error) throw response;
    return { status: response.status || 200, json: async () => response };
  } };
vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), context);
const settle = () => new Promise(resolve => setImmediate(resolve));
async function stage() {
  response = { confirmation_required: true, token: 'one-time-token' };
  elements['sql-input'].value = 'modify';
  elements['sql-form'].listeners.submit({ preventDefault() {} });
  await settle();
  assert.strictEqual(elements['sql-confirmation'].hidden, false);
}
async function run() {
  assert.strictEqual(elements['sql-confirmation'].hidden, true);
  await stage();
  response = { message: 'cancelled' };
  elements['sql-cancel'].listeners.click();
  await settle();
  assert.strictEqual(elements['sql-confirmation'].hidden, true);
  await stage();
  response = { message: 'completed' };
  elements['sql-confirm'].listeners.click();
  await settle();
  assert.strictEqual(requests.at(-1).token, 'one-time-token');
  assert.strictEqual(elements['sql-confirmation'].hidden, true);
  await stage();
  response = new Error('offline failure');
  elements['sql-confirm'].listeners.click();
  await settle();
  assert.strictEqual(elements['sql-confirmation'].hidden, true);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
