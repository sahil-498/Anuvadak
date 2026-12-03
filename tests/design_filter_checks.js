const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const filter = {value: "core_author", addEventListener: (_, callback) => { filter.change = callback; }};
function link(source, target) {
  return {dataset: {source, target}, hidden: false,
          toggleAttribute: function (name, hidden) { assert.strictEqual(name, "hidden"); this.hidden = hidden; }};
}
const links = [link("core_book", "core_author"), link("core_profile", "core_person")];
const document = {getElementById: () => filter, querySelectorAll: () => links};
const code = fs.readFileSync(process.argv[2], "utf8");
assert(!code.includes("innerHTML"));
vm.runInNewContext(code, {document});
assert.deepStrictEqual(links.map(item => item.hidden), [false, true]);
filter.value = "core_person";
filter.change();
assert.deepStrictEqual(links.map(item => item.hidden), [true, false]);
filter.value = "";
filter.change();
assert.deepStrictEqual(links.map(item => item.hidden), [false, false]);
