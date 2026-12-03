// The browser owns its recognition stream. We additionally stop every track
// acquired for permission whenever a session ends or is cancelled.
type Recognition = {
 lang: string; interimResults: boolean; continuous: boolean
 onstart: (() => void) | null; onend: (() => void) | null
 onerror: ((event: {error: string}) => void) | null
 onresult: ((event: {resultIndex: number; results: ArrayLike<{isFinal: boolean; 0: {transcript: string}}>}) => void) | null
 start(): void; stop(): void; abort(): void
}
type RecognitionConstructor = new () => Recognition
type SpeechWindow = Window & { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor }
export type SpeechState = 'idle' | 'permission' | 'listening' | 'processing' | 'error'
export const speechLocales: Record<string, string> = {en:'en-IN', hi:'hi-IN', mr:'mr-IN', gu:'gu-IN', ta:'ta-IN', te:'te-IN'}
export function speechAvailable(): boolean {
 const browser = window as SpeechWindow
 return Boolean((browser.SpeechRecognition || browser.webkitSpeechRecognition) && navigator.mediaDevices?.getUserMedia)
}
export function createSpeechSession(locale: string, state: (value: SpeechState, message?: string) => void, transcript: (value: string) => void) {
 let generation = 0, stream: MediaStream | undefined, recognition: Recognition | undefined
 const release = () => { stream?.getTracks().forEach(track => track.stop()); stream = undefined }
 function cancel(notify = true) {
  generation++; const active = recognition; recognition = undefined
  if (active) { try { active.abort() } catch { /* Already stopped. */ } }
  release(); if (notify) state('idle')
 }
 async function start() {
  cancel(false); const current = generation; state('permission')
  try {
   const acquired = await navigator.mediaDevices.getUserMedia({audio:true})
   if (current !== generation) { acquired.getTracks().forEach(track => track.stop()); return }
   stream = acquired
   const browser = window as SpeechWindow
   const Constructor = browser.SpeechRecognition || browser.webkitSpeechRecognition
   if (!Constructor) throw new Error('unsupported')
   const active = new Constructor(); recognition = active
   active.lang = speechLocales[locale] || speechLocales.en; active.interimResults = false; active.continuous = false
   const parts: string[] = []; let failed = false
   active.onstart = () => { if (current === generation) state('listening') }
   active.onresult = event => { if (current !== generation) return; for (let i = event.resultIndex; i < event.results.length; i++) if (event.results[i].isFinal) parts[i] = event.results[i][0].transcript }
   active.onerror = event => { if (current !== generation) return; failed = true; release(); try { active.abort() } catch { /* Already stopped. */ } state('error', event.error === 'not-allowed' || event.error === 'service-not-allowed' ? 'Microphone permission was denied. You can still type your prompt.' : 'Speech recognition could not finish. Try again or type your prompt.') }
   active.onend = () => { if (current !== generation) return; release(); recognition = undefined; if (failed) return; const value = parts.join(' ').trim(); if (value) { transcript(value); state('idle') } else state('error', 'No speech was recognised. Try again or type your prompt.') }
   active.start()
  } catch (error) {
   if (current !== generation) return
   release(); recognition = undefined
   state('error', error instanceof DOMException && (error.name === 'NotAllowedError' || error.name === 'SecurityError') ? 'Microphone permission was denied. You can still type your prompt.' : 'Speech recognition is unavailable. You can still type your prompt.')
  }
 }
 function stop() { if (!recognition) { cancel(); return } state('processing'); release(); try { recognition.stop() } catch { cancel(); state('error', 'Speech recognition could not finish. You can still type your prompt.') } }
 return {start, stop, cancel}
}
