const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const ts = require('../web/frontend/node_modules/typescript')
const source = fs.readFileSync('web/frontend/src/speech.ts', 'utf8')
const code = ts.transpileModule(source, {compilerOptions: {module: ts.ModuleKind.CommonJS}}).outputText
let active, tracks, permission
class FakeRecognition {
 start() { active = this; this.onstart() }
 stop() { this.stopped = true }
 abort() { this.aborted = true }
}
const context = {exports: {}, window: {SpeechRecognition: FakeRecognition}, navigator: {mediaDevices: {getUserMedia: () => permission()}}, DOMException}
vm.runInNewContext(code, context)
const {createSpeechSession, speechAvailable, speechLocales} = context.exports
function setup() {
 tracks = [{stopped:false, stop() { this.stopped = true }}]
 permission = async () => ({getTracks: () => tracks})
 const states = [], received = []
 const session = createSpeechSession('hi', (state, message) => states.push([state, message]), value => received.push(value))
 return {session, states, received}
}
;(async () => {
 assert.equal(speechAvailable(), true)
 assert.deepEqual(Object.values(speechLocales), ['en-IN','hi-IN','mr-IN','gu-IN','ta-IN','te-IN'])
 let t = setup(); await t.session.start(); assert.equal(active.lang, 'hi-IN'); assert.equal(t.states.at(-1)[0], 'listening')
 t.session.stop(); assert.equal(tracks[0].stopped, true); assert.equal(t.states.at(-1)[0], 'processing')
 active.onresult({resultIndex:0, results:[{isFinal:true, 0:{transcript:'नमस्ते'}}]}); active.onend()
 let prompt = 'Edited while listening'; prompt += ' ' + t.received[0]; assert.equal(prompt, 'Edited while listening नमस्ते'); assert.equal(t.states.at(-1)[0], 'idle')
 t = setup(); await t.session.start(); const cancelled = active; t.session.cancel(); assert.equal(tracks[0].stopped, true); assert.equal(cancelled.aborted, true); cancelled.onend(); assert.equal(t.received.length, 0)
 t = setup(); await t.session.start(); active.onend(); assert.match(t.states.at(-1)[1], /No speech/); assert.equal(tracks[0].stopped, true)
 t = setup(); await t.session.start(); active.onerror({error:'network'}); assert.match(t.states.at(-1)[1], /could not finish/); assert.equal(active.aborted, true); assert.equal(tracks[0].stopped, true)
 t = setup(); permission = async () => { throw new DOMException('denied', 'NotAllowedError') }; await t.session.start(); assert.match(t.states.at(-1)[1], /denied/)
 t = setup(); let resolve; permission = () => new Promise(r => {resolve = r}); const pending = t.session.start(); t.session.cancel(); resolve({getTracks: () => tracks}); await pending; assert.equal(tracks[0].stopped, true)
 context.window.SpeechRecognition = undefined; assert.equal(speechAvailable(), false)
 console.log('Speech adapter checks passed')
})().catch(error => { console.error(error); process.exitCode = 1 })
