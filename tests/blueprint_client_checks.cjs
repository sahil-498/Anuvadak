const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const ts = require('../web/frontend/node_modules/typescript')
const source = fs.readFileSync(process.argv[2], 'utf8')
const js = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText
const context = {exports:{}}
vm.runInNewContext(js, context)
let kills=0, calls=0
const timeline={to(){calls++;return timeline},kill(){kills++}}
const root={querySelector(){return {}},querySelectorAll(){return [{},{}]}}
const stop=context.exports.startBlueprint({timeline({repeat}){assert.equal(repeat,-1);return timeline}},root)
assert.equal(calls,3)
assert.equal(kills,0)
stop()
assert.equal(kills,1)
