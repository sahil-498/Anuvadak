import { useEffect, useRef, useState } from 'react'
import { createSpeechSession, speechAvailable, type SpeechState } from './speech'

export function VoiceInput({locale, adapter, onTranscript}: {locale: string; adapter: string; onTranscript: (text: string) => void}) {
 const [status, setStatus] = useState<SpeechState>('idle')
 const [message, setMessage] = useState('')
 const session = useRef<ReturnType<typeof createSpeechSession> | null>(null)
 const callback = useRef(onTranscript); callback.current = onTranscript
 const available = adapter === 'browser' && speechAvailable()
 useEffect(() => {
  const stop = () => { session.current?.cancel(false); session.current = null }
  window.addEventListener('pagehide', stop)
  return () => { window.removeEventListener('pagehide', stop); stop() }
 }, [])
 useEffect(() => { session.current?.cancel(); session.current = null }, [locale])
 function start() {
  session.current = createSpeechSession(locale, (next, text) => { setStatus(next); setMessage(text || '') }, text => callback.current(text))
  void session.current.start()
 }
 const active = status === 'permission' || status === 'listening' || status === 'processing'
 return <div className="af-voice"><p>Voice input uses your browser’s speech service, which may send audio to its provider. Anuvadak does not upload or retain raw audio. You can type instead.</p>
  {!available ? <p role="status">Voice input is unavailable in this browser or disabled. Type your requirements instead.</p> : <>
   {!active && <button type="button" onClick={start}>Use microphone</button>}
   {active && <><button type="button" onClick={() => session.current?.stop()} disabled={status !== 'listening'}>Stop and use transcript</button> <button type="button" onClick={() => session.current?.cancel()}>Cancel</button></>}
   <p role="status" aria-live="polite">{status === 'permission' ? 'Waiting for microphone permission…' : status === 'listening' ? 'Listening…' : status === 'processing' ? 'Processing speech…' : message}</p>
  </>}
 </div>
}
