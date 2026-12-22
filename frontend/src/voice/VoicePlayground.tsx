import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Mic, MicOff, Square, VolumeX } from 'lucide-react'
import { ApiError, errorMessage, languageNames, request } from '../api'
import type { Agent, Language } from '../api'
import { CitationLink } from '../knowledge/Knowledge'
import type { Citation } from '../knowledge/Knowledge'
import { VoiceAudio } from './audio'
import './voice.css'

type Options = { enabled: boolean; mode: 'mock' | 'live'; llm_provider: 'mock' | 'sarvam' | 'local';
  languages: Language[]; voices: string[]; duration_seconds: number; limitation?: string;
  provider_availability?: 'mock' | 'configured' | 'paused' | 'budget_exhausted';
  stt_model?: string; tts_model?: string; llm_model?: string }

const llmLabel = { mock: 'Mock', sarvam: 'Sarvam with reviewed responses', local: 'Local grounded responses' }
type Usage = {
  stt_submitted_seconds: number; stt_provider_seconds: number | null; tts_submitted_characters: number;
  llm_input_tokens: number | null; llm_output_tokens: number | null; requests: Record<string, number>;
  failed: number; retried: number; rates_configured: boolean; estimated_inr: string; actual_inr: string | null;
  cancelled?: Record<string, number>; estimated_api_per_minute_inr?: string | null;
  estimated_browser_operating_per_minute_inr?: string | null;
}
type Turn = { role: 'user' | 'assistant'; text: string; language: Language; generation: number }
type Timings = { stt_ms?: number | null; llm_ms?: number | null; tts_ms?: number | null;
  llm_first_ms?: number | null; rag_ms?: number | null; vad_start_ms?: number | null; vad_end_ms?: number | null;
  server_first_audio_ms?: number | null }
type Event = Turn & { type: string; state?: string; message?: string; input_rate: number; output_rate: number; citations?: Citation[];
  usage?: Usage; scripted?: boolean; greeting?: boolean; mode?: Options['mode'] } & Timings
type Connection = { media: VoiceAudio; socket?: WebSocket; heartbeat?: number; playbackTimer?: number;
  setupTimer?: number;
  generation: number; firstAudio: boolean; outputRate: number; muted: boolean; suppressGeneration?: number;
  startedAt: number; mic: boolean; lastPong: number; endOfSpeech?: number; firstLoud?: number;
  lastLoud?: number; lastMeter?: number; speaking: boolean; levels: number[] }

const states: Record<string, string> = { idle: 'Ready', initializing: 'Connecting', listening: 'Listening',
  processing: 'Thinking', speaking: 'Speaking', interrupted: 'Interrupted', waiting: 'Waiting',
  escalation: 'Offering follow-up', recovering: 'Recovering', complete: 'Completed', error: 'Connection interrupted' }

export function VoicePlayground({ onExpired }: { onExpired: () => void }) {
  const [options, setOptions] = useState<Options>()
  const [agents, setAgents] = useState<Agent[]>([])
  const [agentId, setAgentId] = useState('')
  const [language, setLanguage] = useState<Language | 'auto'>('te-IN')
  const [voice, setVoice] = useState('')
  const [state, setState] = useState('idle')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const [evidence, setEvidence] = useState<{ generation: number; citations: Citation[] }>()
  const [partial, setPartial] = useState('')
  const [seconds, setSeconds] = useState(0)
  const [usage, setUsage] = useState<Usage>()
  const [levels, setLevels] = useState<number[]>([])
  const [latency, setLatency] = useState<number>()
  const [barge, setBarge] = useState<number>()
  const [timings, setTimings] = useState<Timings>()
  const [muted, setMuted] = useState(false)
  const [active, setActive] = useState(false)
  const [microphone, setMicrophone] = useState(false)
  const [volume, setVolume] = useState(65)
  const [optionsVersion, setOptionsVersion] = useState(0)
  const [liveConsent, setLiveConsent] = useState(false)
  const [activeLanguage, setActiveLanguage] = useState<Language>('te-IN')
  const connection = useRef<Connection | null>(null)
  const transcriptLog = useRef<HTMLDivElement>(null)

  function release(current: Connection) {
    if (connection.current !== current) return
    connection.current = null
    window.clearInterval(current.heartbeat)
    window.clearTimeout(current.playbackTimer)
    window.clearTimeout(current.setupTimer)
    current.socket?.close()
    current.media.close()
  }

  useEffect(() => {
    const controller = new AbortController()
    void request<Options>('/api/v1/voice/options', { signal: controller.signal }).then(result => {
      setOptions(result); setVoice(previous => result.voices.includes(previous) ? previous : (result.voices[0] ?? ''))
    }, failure => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [onExpired, optionsVersion])

  useEffect(() => {
    const controller = new AbortController()
    void request<Agent[]>('/api/v1/agents', { signal: controller.signal }).then(setAgents, failure => {
      if (!controller.signal.aborted && failure instanceof ApiError && failure.status === 401) onExpired()
    })
    return () => controller.abort()
  }, [onExpired])

  useEffect(() => () => { if (connection.current) release(connection.current) }, [])
  useEffect(() => {
    if (!active) return
    const interval = window.setInterval(() => {
      if (connection.current) setSeconds(Math.floor((performance.now() - connection.current.startedAt) / 1000))
    }, 250)
    return () => window.clearInterval(interval)
  }, [active])
  useEffect(() => {
    const log = transcriptLog.current
    if (log) log.scrollTop = log.scrollHeight
  }, [turns])

  function end(current: Connection, message: string, status = 'complete') {
    release(current)
    setActive(false); setMicrophone(false); setLevels([]); setPartial(''); setState(status)
    if (status === 'error') setError(message)
    else setNotice(message)
  }

  function send(current: Connection, fields: object) {
    if (current.socket?.readyState === WebSocket.OPEN) current.socket.send(JSON.stringify(fields))
  }

  function attach(current: Connection, socket: WebSocket) {
    socket.onopen = () => send(current, { type: 'start', language, voice, agent_id: agentId || null, live_consent: liveConsent })
    socket.onclose = () => {
      if (connection.current === current) end(current, 'The voice connection closed. Check your sign-in or start a new session.', 'error')
    }
    socket.onmessage = ({ data }: MessageEvent<string | ArrayBuffer>) => {
      if (connection.current !== current) return
      if (typeof data !== 'string') {
        if (data.byteLength < 6) return
        const generation = new DataView(data).getUint32(0, true)
        if (generation !== current.generation || generation === current.suppressGeneration) return
        const delay = current.media.play(data.slice(4), current.outputRate)
        if (!current.firstAudio && delay !== undefined) {
          current.firstAudio = true
          if (current.endOfSpeech !== undefined) setLatency(Math.round(performance.now() + delay - current.endOfSpeech))
        }
        return
      }
      const event = JSON.parse(data) as Event
      if (event.usage) setUsage(event.usage)
      if (event.type === 'closed') { end(current, event.message ?? 'Conversation ended.', event.state ?? 'error'); return }
      if (event.type === 'ready') {
        if (event.mode !== options?.mode) {
          end(current, 'Voice mode changed. Review the refreshed provider settings and start again.', 'error')
          setOptionsVersion(version => version + 1)
          return
        }
        window.clearTimeout(current.setupTimer)
        setState('listening'); setMicrophone(current.mic); setActiveLanguage(event.language)
        current.outputRate = event.output_rate
        current.heartbeat = window.setInterval(() => {
          if (performance.now() - current.lastPong > 19_000) end(current, 'Voice heartbeat timed out. Start a new session.', 'error')
          else send(current, { type: 'ping' })
        }, 6000)
        void current.media.captureFrames(event.input_rate, (pcm, level) => {
          if (connection.current !== current || current.muted || socket.readyState !== WebSocket.OPEN) return
          const now = performance.now()
          if (level >= .013) {
            if (current.speaking && level >= .023 && (current.firstLoud === undefined || now - (current.lastLoud ?? 0) > 100)) {
              current.firstLoud = now
            }
            current.lastLoud = now
          }
          if (socket.bufferedAmount > 20_000) { end(current, 'The connection could not keep up with audio. Start a new session.', 'error'); return }
          socket.send(pcm)
          current.levels.push(Math.min(1, level * 9))
          if (current.levels.length > 24) current.levels.shift()
          if (now - (current.lastMeter ?? 0) > 65) { setLevels([...current.levels]); current.lastMeter = now }
        }).catch(() => end(current, 'The browser could not initialize microphone processing. Check permissions and retry.', 'error'))
        return
      }
      if (event.type === 'pong') { current.lastPong = performance.now(); return }
      if (event.generation !== undefined && event.generation < current.generation) return
      if (event.generation !== undefined && event.generation !== current.generation) {
        current.generation = event.generation; current.firstAudio = false; current.endOfSpeech = undefined
      }
      switch (event.type) {
        case 'state':
          current.speaking = event.state === 'speaking'
          if (current.speaking) current.firstLoud = undefined
          setState(event.state ?? 'listening')
          break
        case 'interrupt': case 'clear':
          setEvidence(undefined)
          current.media.clearPlayback(); window.clearTimeout(current.playbackTimer); setPartial('')
          if (event.type === 'interrupt' && current.firstLoud !== undefined) {
            setBarge(Math.round(performance.now() - current.firstLoud))
          }
          break
        case 'speech_start': setPartial(''); break
        case 'speech_end':
          current.endOfSpeech = event.scripted ? performance.now() : current.lastLoud
          break
        case 'partial': setPartial(event.text); break
        case 'knowledge': setEvidence({ generation: event.generation, citations: event.citations ?? [] }); break
        case 'transcript':
          setTurns(previous => [...previous, event]); setPartial(''); setActiveLanguage(event.language)
          break
        case 'notice': setNotice(event.message ?? ''); break
        case 'timings': setTimings(event); break
        case 'reply_end':
          current.playbackTimer = window.setTimeout(() => send(current, { type: 'played', generation: event.generation }),
            current.media.tailMs() + 25)
          break
      }
    }
  }

  async function start(mic: boolean) {
    if (!options?.enabled || connection.current || (options.mode === 'live' && (!mic || !liveConsent))) return
    setState('initializing'); setError(''); setNotice(''); setTurns([]); setEvidence(undefined); setPartial(''); setSeconds(0)
    setUsage(undefined); setLatency(undefined); setBarge(undefined); setTimings(undefined); setMuted(false); setActive(true)
    let current: Connection | undefined
    try {
      const media = new VoiceAudio()
      current = { media, generation: 0, firstAudio: false, outputRate: 24000, muted: false,
        startedAt: performance.now(), mic, lastPong: performance.now(), speaking: false, levels: [] }
      connection.current = current
      await media.context.resume()
      media.volume(volume / 100)
      if (mic) await media.enableMicrophone()
      if (connection.current !== current) return
      const url = new URL('/api/v1/voice/session', location.href)
      url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const socket = new WebSocket(url)
      socket.binaryType = 'arraybuffer'
      current.socket = socket
      current.setupTimer = window.setTimeout(() => end(current!, 'The voice server did not respond. Start a new session.', 'error'), 12_000)
      attach(current, socket)
    } catch (failure) {
      const message = failure instanceof DOMException && failure.name === 'NotAllowedError'
        ? 'Microphone permission was denied. Allow access in your browser and try again.'
        : failure instanceof DOMException && failure.name === 'NotFoundError'
          ? options.mode === 'live' ? 'No microphone was found. Connect a microphone and try again.'
            : 'No microphone was found. Connect a microphone or use simulated input.' : errorMessage(failure)
      if (current && connection.current === current) end(current, message, 'error')
      if (!current) { setActive(false); setState('error'); setError(message) }
    }
  }

  function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const current = connection.current
    if (!current) return
    const fields = new FormData(event.currentTarget)
    const text = String(fields.get('utterance')).trim()
    if (!text) return
    send(current, { type: 'mock_turn', text, language: fields.get('detected') })
    event.currentTarget.reset()
  }

  function toggleMute() {
    const current = connection.current
    if (!current) return
    current.muted = !current.muted
    current.media.pauseMicrophone(current.muted)
    send(current, { type: current.muted ? 'mute' : 'unmute' })
    setMuted(current.muted); setLevels([])
  }

  return <>
    <div className="page-heading voice-heading"><div><h1>Voice Playground</h1><p>Test multilingual property enquiries in your browser.</p></div>
      {options && <span className="voice-mode">{options.mode === 'mock' ? 'Mock providers'
        : `Live pilot · Sarvam speech · ${llmLabel[options.llm_provider]}`}</span>}
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="voice-notice">{notice}</p>}
    {!options && error && <button className="secondary" onClick={() => { setError(''); setOptionsVersion(optionsVersion + 1) }}>Retry configuration</button>}
    {options && !options.enabled && <p className="voice-notice">{options.limitation ??
      'An administrator or operator account is required to start a voice session.'}
      {options.provider_availability === 'paused' && <> <button className="secondary"
        onClick={() => setOptionsVersion(version => version + 1)}>Refresh availability</button></>}
    </p>}
    <div className="voice-grid">
      <section className="panel voice-console" aria-label="Voice controls">
        <div className="panel-heading"><h2>Session</h2><span className="voice-timer">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</span></div>
        <div className="voice-body">
          <div className="voice-status"><span role="status" className="voice-state">{states[state]}</span>
            <span>{languageNames[activeLanguage]}</span></div>
          <div className="voice-meter" role="img" aria-label={microphone && !muted ? 'Microphone activity levels' : 'Microphone inactive'}>
            {Array.from({length: 24}, (_, index) => <span key={index} style={{height: `${8 + 85 * (levels[index] ?? 0)}%`}} />)}
          </div>
          {options?.mode === 'live' && <div className="voice-pilot-controls">
            <p className="voice-hint">
              {options.stt_model} · {options.tts_model}{options.llm_model ? ` · ${options.llm_model}` : ''}
              {options.provider_availability === 'configured' ? ' · Configured, checked when used' : ''}
            </p>
            <label><input type="checkbox" checked={liveConsent} disabled={active || !options.enabled}
              onChange={event => setLiveConsent(event.target.checked)} />
              I’m using synthetic or authorized pilot speech and agree to send audio to Sarvam.
            </label>
          </div>}
          <p className="voice-mic"><span className={microphone && !muted ? 'status-dot good' : 'status-dot'} />
            {microphone ? muted ? 'Microphone muted' : 'Microphone active' : 'Microphone inactive'}</p>
          <div className="form-grid voice-form">
            <label className="operations-wide">Test agent<select value={agentId} disabled={active} onChange={event => {
              setAgentId(event.target.value)
              const selected = agents.find(agent => agent.id === event.target.value)
              if (selected) setLanguage(selected.language)
            }}><option value="">Workspace voice settings</option>
              {agents.map(agent => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label>
            <label>Language<select aria-label="Language" value={language} disabled={active} onChange={event => setLanguage(event.target.value as Language | 'auto')}>
              <option value="auto">Auto Detect</option>{(options?.languages ?? ['te-IN'] as Language[]).map(code =>
                <option key={code} value={code}>{languageNames[code]}</option>)}</select></label>
            <label>Voice<select aria-label="Voice" value={voice} disabled={active} onChange={event => setVoice(event.target.value)}>
              {(options?.voices ?? []).map(label => <option key={label}>{label}</option>)}</select></label>
          </div>
          <div className="voice-actions">
            {active ? <><button className="secondary" disabled={!microphone} onClick={toggleMute}>
              {muted ? <MicOff size={16} /> : <Mic size={16} />}{muted ? 'Unmute' : 'Mute'}</button>
              <button className="primary" onClick={() => {
                const current = connection.current
                if (!current) return
                send(current, { type: 'end' }); current.media.clearPlayback()
                if (current.socket?.readyState !== WebSocket.OPEN) end(current, 'Conversation ended.')
              }}><Square size={15} /> End conversation</button></> : <>
              <button className="primary" disabled={!options?.enabled || (options.mode === 'live' && !liveConsent)}
                onClick={() => void start(true)}><Mic size={16} /> Start conversation</button>
              {options?.mode === 'mock' && <button className="secondary" disabled={!options.enabled} onClick={() => void start(false)}>Start with simulated input</button>}</>}
          </div>
          <label className="voice-volume">Playback volume<input type="range" min="0" max="100" value={volume}
            onChange={event => { const value = Number(event.target.value); setVolume(value); connection.current?.media.volume(value / 100) }} /></label>
          {active && <button className="secondary" disabled={state !== 'speaking'} onClick={() => {
            const current = connection.current
            if (!current) return
            current.suppressGeneration = current.generation; current.media.clearPlayback()
            send(current, { type: 'stop_playback', generation: current.generation })
          }}><VolumeX size={16} /> Stop playback</button>}
          {options?.mode === 'mock' && <p className="voice-hint">Mock audio uses tones and microphone input produces a sample transcript. Use simulated input to test exact utterances.</p>}
        </div>
      </section>
      <section className="panel voice-transcript" aria-label="Conversation transcript">
        <div className="panel-heading"><h2>Conversation</h2></div>
        <div className="voice-turns" ref={transcriptLog} role="log" aria-label="Final transcript" aria-live="polite">
          {!turns.length && <p className="empty">Start a session to see the transcript.</p>}
          {turns.map((turn, index) => <article key={index} className={turn.role}>
            <strong>{turn.role === 'assistant' ? 'Yoshitha Agent' : 'You'}</strong><p lang={turn.language}>{turn.text}</p></article>)}
        </div>
        {partial && <p className="voice-partial">Interim transcript <span>{partial}</span></p>}
        {evidence && evidence.citations.length > 0 && turns.some(turn => turn.role === 'assistant' && turn.generation === evidence.generation) &&
          <div aria-label="Verified knowledge sources"><strong>Verified sources</strong><ul>{evidence.citations.map((citation, index) =>
            <li key={index}><CitationLink citation={citation} /> · v{citation.version}</li>)}</ul></div>}
        {active && !microphone && options?.mode === 'mock' && state !== 'initializing' && <form className="form-grid voice-simulate" onSubmit={simulate}>
          <label>Simulated utterance<input name="utterance" maxLength={600} required /></label>
          <label>Simulated language<select name="detected" defaultValue="te-IN">{options.languages.map(code =>
            <option key={code} value={code}>{languageNames[code]}</option>)}</select></label>
          <button className="secondary">Send utterance</button>
        </form>}
      </section>
      <section className="panel voice-metrics" aria-label="Voice performance and usage">
        <div className="panel-heading"><h2>Performance and usage</h2></div>
        <dl className="status-list">
          <div><dt>Estimated playback onset</dt><dd>{latency === undefined ? '—' : `${latency} ms`}</dd></div>
          <div><dt>Microphone onset to playback stop</dt><dd>{barge === undefined ? '—' : `${barge} ms`}</dd></div>
          <div><dt>Server STT / LLM / TTS</dt><dd>{timings ? [timings.stt_ms, timings.llm_ms, timings.tts_ms]
            .map(value => value == null ? '—' : `${value} ms`).join(' / ') : '—'}</dd></div>
          <div><dt>VAD onset / endpoint hold</dt><dd>{timings ? [timings.vad_start_ms, timings.vad_end_ms]
            .map(value => value == null ? '—' : `${value} ms`).join(' / ') : '—'}</dd></div>
          <div><dt>Retrieval / LLM first token</dt><dd>{timings ? [timings.rag_ms, timings.llm_first_ms]
            .map(value => value == null ? '—' : `${value} ms`).join(' / ') : '—'}</dd></div>
          <div><dt>Server response to first audio</dt><dd>{timings?.server_first_audio_ms == null ? '—' : `${timings.server_first_audio_ms} ms`}</dd></div>
          <div><dt>STT audio sent / provider-reported</dt><dd>{usage ? `${usage.stt_submitted_seconds.toFixed(2)} s / ${usage.stt_provider_seconds ?? '—'}` : '—'}</dd></div>
          <div><dt>TTS characters submitted</dt><dd>{usage?.tts_submitted_characters ?? '—'}</dd></div>
          <div><dt>LLM tokens in / out</dt><dd>{usage ? `${usage.llm_input_tokens ?? '—'} / ${usage.llm_output_tokens ?? '—'}` : '—'}</dd></div>
          <div><dt>Requests / failed / retried</dt><dd>{usage ? `${Object.values(usage.requests).reduce((a, b) => a + b, 0)} / ${usage.failed} / ${usage.retried}` : '—'}</dd></div>
          <div><dt>Cancelled STT / TTS / LLM</dt><dd>{usage?.cancelled ? ['stt', 'tts', 'llm'].map(name => usage.cancelled?.[name] ?? 0).join(' / ') : '—'}</dd></div>
          <div><dt>Estimated API cost / billed cost</dt><dd>{usage ? `${usage.rates_configured ? '₹' + usage.estimated_inr : 'Rates unset'} / ${usage.actual_inr === null ? 'Account invoice required' : '₹' + usage.actual_inr}` : '—'}</dd></div>
          {options?.mode === 'live' && <div><dt>Estimated API / operating cost per browser minute</dt>
            <dd>{[usage?.estimated_api_per_minute_inr, usage?.estimated_browser_operating_per_minute_inr]
              .map(cost => cost == null ? '—' : `₹${cost}`).join(' / ')}</dd></div>}
        </dl>
      </section>
    </div>
  </>
}
