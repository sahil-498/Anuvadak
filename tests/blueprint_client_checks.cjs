const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const ts = require('../web/frontend/node_modules/typescript')
const source = fs.readFileSync(process.argv[2], 'utf8')
const js = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText
const context = {exports:{}}
vm.runInNewContext(js, context)
let calls=0
const progBar={style:{width:''}}
const root={querySelector(sel){return sel==='.prog-fill'?progBar:null},querySelectorAll(){return [{},{}]}}
const stop=context.exports.startBlueprint({timeline(){calls++;return {to(){return this},kill(){}}}},root)
assert.equal(calls,0)
assert.equal(progBar.style.width,'68%')
assert.equal(typeof stop,'function')
stop()
const stopEmpty=context.exports.startBlueprint(null,{querySelector(){return null},querySelectorAll(){return []}})
assert.equal(typeof stopEmpty,'function')
stopEmpty()
