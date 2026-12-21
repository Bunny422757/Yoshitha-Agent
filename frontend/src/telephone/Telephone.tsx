import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, errorMessage, languageNames, post, request } from '../api'
import type { Language } from '../api'
import './telephone.css'

const root = '/api/v1/telephony'
const states = ['queued', 'initiated', 'ringing', 'answered', 'connected', 'in_progress', 'on_hold',
  'transferring', 'completed', 'unanswered', 'busy', 'rejected', 'cancelled', 'failed']
const terminal = new Set(states.slice(8))
const label = (value: string) => value.replaceAll('_', ' ')
const time = (value?: string | null) => value ? new Date(value).toLocaleTimeString() : '—'
type Choice = { id: string; name: string }
type Options = { mode: 'mock'; disabled: boolean; can_start: boolean; agents: Choice[]; contacts: (Choice & { masked_number: string })[] }
type Citation = { title: string; url: string | null }
type Call = { id: string; agent: string; masked_number: string; direction: string; language: string; status: string;
  created_at: string; started_at: string | null; connected_at: string | null; ended_at: string | null; connected_seconds: number; billed_seconds: number;
  outcome: string | null; failure: string | null; estimated_inr: string; handoff_status?: string | null;
  provider_reference?: string | null; timeline?: { event: string; applied: boolean; at: string }[];
  usage?: { citations?: Citation[]; tts_submitted_characters?: number; stt_submitted_seconds?: number; interruptions?: number };
  handoffs?: { id: string; kind: string; state: string }[]; transcripts_enabled?: boolean }
type Turn = { role: string; text: string }
type Playback = { socket: WebSocket; audio?: AudioContext; nodes: Set<AudioBufferSourceNode>; stopAt: number;
  stream: string; sequence: number; firstSpeech?: number; timers: number[] }
type Props = { onExpired: () => void; isAdmin: boolean }

function stopPlayback(connection: Playback) {
  for (const node of connection.nodes) { try { node.stop() } catch { /* already finished */ } }
  connection.nodes.clear()
  connection.stopAt = connection.audio?.currentTime ?? 0
}

function play(connection: Playback, encoded: string) {
  const audio = connection.audio
  if (!audio || audio.state !== 'running') return
  const raw = atob(encoded)
  if (!raw.length) return
  const buffer = audio.createBuffer(1, raw.length, 8000)
  const samples = buffer.getChannelData(0)
  for (let i = 0; i < raw.length; i++) {
    const value = ~raw.charCodeAt(i) & 255
    const magnitude = (((value & 15) << 3) + 132) << ((value >> 4) & 7)
    samples[i] = ((value & 128) ? 132 - magnitude : magnitude - 132) / 32768 * .5
  }
  if (connection.nodes.size >= 100) { stopPlayback(connection); return }
  const source = audio.createBufferSource()
  source.buffer = buffer; source.connect(audio.destination)
  connection.stopAt = Math.max(connection.stopAt, audio.currentTime)
  source.start(connection.stopAt)
  connection.stopAt += buffer.duration
  connection.nodes.add(source)
  source.onended = () => { connection.nodes.delete(source); source.disconnect() }
}

function Timeline({ call }: { call: Call }) {
  return <section className="panel phone-panel"><h2>Lifecycle timeline</h2>
    {call.timeline?.length ? <ol className="phone-timeline">{call.timeline.map((item, index) =>
      <li key={index}><time>{time(item.at)}</time><span>{label(item.event)}{item.applied ? '' : ' · ignored'}</span></li>)}</ol>
      : <p>No lifecycle events recorded.</p>}
  </section>
}

function CallSummary({ call }: { call: Call }) {
  return <dl className="phone-summary">
    <div><dt>Status</dt><dd>{label(call.status)}</dd></div>
    <div><dt>Connected</dt><dd>{call.connected_seconds} s</dd></div>
    <div><dt>Estimated cost</dt><dd>₹{Number(call.estimated_inr).toFixed(2)}</dd></div>
    <div><dt>Outcome</dt><dd>{call.outcome ? label(call.outcome) : '—'}</dd></div>
  </dl>
}

function Citations({ items = [] }: { items?: Citation[] }) {
  return items.length > 0 && <div><h3>Approved source citations</h3><ul>{items.map((source, i) =>
    <li key={i}>{source.url && /^https:\/\/www\.yoshithainfra\.in\//i.test(source.url)
      ? <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a> : source.title}</li>)}</ul></div>
}

export function TelephonePlayground({ onExpired, isAdmin }: Props) {
  const [options, setOptions] = useState<Options>()
  const [call, setCall] = useState<Call>()
  const [input, setInput] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const [voice, setVoice] = useState('')
  const [citations, setCitations] = useState<Citation[]>([])
  const [meter, setMeter] = useState<{ stt_submitted_seconds?: number; tts_submitted_characters?: number; estimated_inr?: string }>({})
  const [latency, setLatency] = useState<number>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const ref = useRef<Playback | null>(null)
  const identifier = call?.id
  const active = call && !terminal.has(call.status)

  function fail(failure: unknown) {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    else setError(errorMessage(failure))
  }
  function disconnect() {
    const connection = ref.current
    if (!connection) return
    ref.current = null
    connection.timers.forEach(timer => window.clearTimeout(timer))
    stopPlayback(connection); connection.socket.close()
    void connection.audio?.close().catch(() => undefined)
  }
  function refresh() { return request<Options>(root + '/options').then(setOptions) }
  useEffect(() => { void refresh().catch(fail); return disconnect }, [onExpired])
  useEffect(() => {
    if (!identifier || !active) return
    let current = true
    const id = window.setInterval(() => {
      void request<Call>(root + '/calls/' + identifier).then(result => {
        if (current) setCall(result)
      }).catch(fail)
    }, 500)
    return () => { current = false; window.clearInterval(id) }
  }, [identifier, Boolean(active), onExpired])

  async function act(run: () => Promise<void>) {
    setError(''); setBusy(true)
    try { await run() } catch (failure) { fail(failure) } finally { setBusy(false) }
  }

  function dial(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    void act(async () => {
      disconnect(); setTurns([]); setCitations([]); setLatency(undefined); setVoice(''); setMeter({})
      const result = await post<{ id: string }>(root + '/calls', {
        key: crypto.randomUUID(), agent_id: form.get('agent'), contact_id: form.get('contact'),
        language: form.get('language'), direction: form.get('direction'), scenario: 'manual', category: 'service',
      })
      setCall(await request<Call>(root + '/calls/' + result.id))
    })
  }

  function transition(target: string) {
    if (!call) return
    void act(async () => {
      const result = await post<{ status: string; applied: boolean }>(root + '/calls/' + call.id + '/event', { target, key: crypto.randomUUID() })
      if (!result.applied && result.status !== target) setError('The call moved to another state. Check the timeline and try again.')
      if (terminal.has(target)) disconnect()
      setCall(await request<Call>(root + '/calls/' + call.id))
    })
  }

  function attach() {
    if (!call?.provider_reference || ref.current) return
    setError('')
    let audio: AudioContext | undefined
    try { audio = new AudioContext(); void audio.resume().catch(() => undefined) } catch { /* transcript remains available */ }
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    const socket = new WebSocket(protocol + '//' + location.host + root + '/media/' + call.id)
    const connection: Playback = { socket, audio, sequence: 0, stream: crypto.randomUUID(), timers: [], nodes: new Set(), stopAt: 0 }
    ref.current = connection
    socket.onopen = () => socket.send(JSON.stringify({ event: 'start', start: {
      callId: call.provider_reference, streamId: connection.stream, tracks: ['inbound'],
      mediaFormat: {encoding: 'audio/x-mulaw', sampleRate: 8000},
    } }))
    socket.onmessage = ({ data }) => {
      if (ref.current !== connection) return
      const frame = JSON.parse(data)
      if (frame.event === 'playAudio') play(connection, frame.media.payload)
      if (frame.event === 'clearAudio') {
        stopPlayback(connection)
        if (connection.firstSpeech !== undefined) setLatency(Math.round(performance.now() - connection.firstSpeech))
      }
      if (frame.event === 'checkpoint') {
        const delay = Math.max(0, (connection.stopAt - (audio?.currentTime ?? 0)) * 1000)
        const checkpoint = window.setTimeout(() => {
          if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({
            event: 'playedStream', streamId: connection.stream, name: frame.name,
          }))
        }, delay)
        connection.timers.push(checkpoint)
      }
      if (frame.event === 'voice') {
        const item = frame.data
        if (item.type === 'ready') {
          setVoice('Listening')
          setCall(previous => previous?.id === call.id && previous.status === 'answered'
            ? { ...previous, status: 'in_progress', connected_at: new Date().toISOString() } : previous)
        }
        if (item.type === 'state') setVoice(label(item.state))
        if (item.type === 'transcript') setTurns(previous => [...previous, { role: item.role, text: item.text }])
        if (item.type === 'knowledge') setCitations(item.citations)
        if (item.type === 'usage') setMeter(item.usage)
        if (item.type === 'closed') setVoice(item.message ?? 'Call ended')
      }
    }
    const heartbeat = window.setInterval(() => {
      if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ event: 'control', control: { type: 'ping' } }))
    }, 8000)
    connection.timers.push(heartbeat)
    socket.onclose = () => {
      if (ref.current === connection) {
        disconnect(); setVoice('Disconnected')
        void request<Call>(root + '/calls/' + call.id).then(setCall).catch(fail)
      }
    }
  }

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const connection = ref.current
    if (!input.trim() || connection?.socket.readyState !== WebSocket.OPEN) return
    connection.socket.send(JSON.stringify({ event: 'control', control: { type: 'mock_turn', text: input.trim() } }))
    setInput('')
  }

  function voiceFrames() {
    const connection = ref.current
    if (connection?.socket.readyState !== WebSocket.OPEN) return
    connection.firstSpeech = performance.now()
    for (let i = 0; i < 33; i++) {
      const timer = window.setTimeout(() => {
        if (connection.socket.readyState !== WebSocket.OPEN) return
        const pulse = String.fromCharCode(156).repeat(10) + String.fromCharCode(28).repeat(10)
        const payload = btoa(i < 9 ? pulse.repeat(8) : String.fromCharCode(255).repeat(160))
        connection.socket.send(JSON.stringify({ event: 'media', streamId: connection.stream,
          sequenceNumber: ++connection.sequence, media: { track: 'inbound', payload } }))
      }, i * 20)
      connection.timers.push(timer)
    }
  }

  async function record(kind: string) {
    if (!call) return
    await act(async () => {
      await post(root + '/calls/' + call.id + '/outcome', { kind, customer_confirmed: true })
      setCall(await request<Call>(root + '/calls/' + call.id))
    })
  }

  return <>
    <div className="page-heading"><div><h1>Telephony Playground</h1><p>Run an inbound or outbound call simulation with an existing agent and a fictional contact.</p></div>
      <a className="secondary phone-link" href="#calls">Call History</a></div>
    <p className="phone-mode"><strong>Mock telephony</strong> · G.711 telephone audio and simulated speech</p>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="panel phone-panel"><h2>Call setup</h2>
      {!isAdmin ? <p>An administrator is required to start a simulated call.</p> : <>
        {!options?.agents.length && options && <p><a href="#agents">Create an AI agent</a> to begin.</p>}
        {!options?.contacts.length && options && <button className="secondary" disabled={busy}
          onClick={() => void act(async () => { await post(root + '/fixtures'); await refresh() })}>Create synthetic contacts</button>}
        <form className="phone-form" onSubmit={dial}>
          <label>AI agent <select name="agent" required defaultValue=""><option value="">Select agent</option>
            {options?.agents.map(agent => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label>
          <label>Synthetic contact <select name="contact" required defaultValue=""><option value="">Select contact</option>
            {options?.contacts.map(item => <option key={item.id} value={item.id}>{item.name} · {item.masked_number}</option>)}</select></label>
          <label>Preferred language <select name="language" defaultValue="auto"><option value="auto">Auto Detect</option>
            {Object.entries(languageNames).map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select></label>
          <label>Direction <select name="direction"><option value="outbound">Outbound</option><option value="inbound">Inbound</option></select></label>
          <button className="primary" disabled={busy || !!active || !!options?.disabled || !options?.agents.length || !options.contacts.length}>Start simulated call</button>
        </form></>}
    </section>
    {call && <>
      <section className="panel phone-panel"><h2>Active simulation</h2><CallSummary call={call} />
        <p className="phone-hint">{call.agent} · {call.masked_number} · {call.id}</p>
        {active && <div className="phone-actions">
          {call.status === 'initiated' && <button className="secondary" disabled={busy} onClick={() => transition('ringing')}>Simulate ringing</button>}
          {['initiated', 'ringing'].includes(call.status) && [
            ['answered', 'Simulate answer'], ['busy', 'Simulate busy'], ['unanswered', 'Simulate unanswered'],
          ].map(([state, name]) => <button className="secondary" disabled={busy} key={state} onClick={() => transition(state)}>{name}</button>)}
          {call.status === 'answered' && <button className="primary" onClick={attach}>Connect simulated audio</button>}
          {call.status === 'in_progress' && <button className="secondary" disabled={busy} onClick={() => transition('on_hold')}>Simulate hold</button>}
          {['on_hold', 'transferring'].includes(call.status) && <button className="secondary" disabled={busy} onClick={() => transition('in_progress')}>Resume conversation</button>}
          {call.status === 'in_progress' && call.handoffs?.some(item => item.kind === 'human_assistance_requested') &&
            <button className="secondary" disabled={busy} onClick={() => transition('transferring')}>Simulate human transfer</button>}
          <button className="secondary" disabled={busy} onClick={() => transition(call.connected_at ? 'completed' : 'cancelled')}>End simulated call</button>
        </div>}
      </section>
      <div className="phone-grid">
        <section className="panel phone-panel"><h2>Conversation activity</h2>
          <p role="status">{voice || 'Audio connects after the simulated call is answered.'}</p>
          {latency !== undefined && <p>Interruption to playback clear · {latency} ms</p>}
          <div className="phone-turns" role="log" aria-label="Telephone conversation">
            {turns.map((turn, i) => <p key={i}><strong>{turn.role === 'user' ? 'Customer' : 'Assistant'}</strong> {turn.text}</p>)}
          </div>
          {active && voice && voice !== 'Disconnected' && <>
            <form className="phone-form" onSubmit={submit}>
              <label>Simulated customer dialogue <input value={input} onChange={e => setInput(e.target.value)} maxLength={600} placeholder="Type what the customer says" required /></label>
              <button className="primary">Send dialogue</button>
            </form>
            <div className="phone-actions"><button className="secondary" onClick={voiceFrames}>Simulate speech interruption</button>
              <button className="secondary" disabled={busy} onClick={() => void record('human_assistance_requested')}>Record confirmed human request</button>
            </div></>}
          <p className="phone-hint">Speech estimate ₹{meter.estimated_inr ?? '0'} · STT {meter.stt_submitted_seconds ?? 0} s · TTS {meter.tts_submitted_characters ?? 0} characters</p>
          <Citations items={citations.length ? citations : call.usage?.citations} />
        </section>
        <Timeline call={call} />
      </div>
    </>}
  </>
}

export function CallHistory({ onExpired, isAdmin }: Props) {
  const [items, setItems] = useState<Call[]>([])
  const [detail, setDetail] = useState<Call>()
  const [status, setStatus] = useState('')
  const [query, setQuery] = useState('')
  const [currentQuery, setCurrentQuery] = useState({ status: '', q: '' })
  const [page, setPage] = useState(1)
  const [more, setMore] = useState(false)
  const [error, setError] = useState('')
  const [transcript, setTranscript] = useState<{ sequence: number; speaker: string; text: string }[]>()
  function fail(failure: unknown) {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    else setError(errorMessage(failure))
  }
  useEffect(() => {
    void request<{ items: Call[]; has_more: boolean }>(root + '/calls?' + new URLSearchParams({
      ...currentQuery, page: String(page),
    })).then(result => { setItems(result.items); setMore(result.has_more) }, fail)
  }, [currentQuery, page, onExpired])

  function open(id: string) {
    setTranscript(undefined); setError('')
    void request<Call>(root + '/calls/' + id).then(setDetail, fail)
  }

  return <>
    <div className="page-heading"><div><h1>Call History</h1><p>Review simulated calls, their lifecycle, and customer requests awaiting staff action.</p></div>
      <a className="secondary phone-link" href="#telephone">Telephony Playground</a></div>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="panel phone-panel">
      <form className="phone-form" onSubmit={e => { e.preventDefault(); setPage(1); setCurrentQuery({ status, q: query }) }}>
        <label>Search ID, agent or last digits <input value={query} onChange={e => setQuery(e.target.value)} maxLength={80} /></label>
        <label>Call status <select value={status} onChange={e => setStatus(e.target.value)}><option value="">All states</option>
          {states.map(state => <option key={state} value={state}>{label(state)}</option>)}</select></label>
        <button className="secondary">Apply filters</button>
        {isAdmin && <a className="secondary phone-link" href={root + '/export'} download>Export history CSV</a>}
      </form>
      <div className="phone-table"><table><thead><tr><th>Call ID</th><th>Telephone</th><th>Agent</th><th>Language</th><th>Status</th>
        <th>Start</th><th>End</th><th>Connected</th><th>Outcome</th><th>Estimate</th><th>Handoff</th></tr></thead>
        <tbody>{items.map(call => <tr key={call.id}><td><button className="phone-text" title={call.id} onClick={() => open(call.id)}>{call.id.slice(0, 8)}</button></td>
          <td>{call.masked_number}</td><td>{call.agent}</td><td>{languageNames[call.language as Language] ?? 'Auto'}</td>
          <td>{label(call.status)}</td><td>{time(call.started_at)}</td><td>{time(call.ended_at)}</td><td>{call.connected_seconds} s</td>
          <td>{call.outcome ? label(call.outcome) : '—'}</td><td>₹{Number(call.estimated_inr).toFixed(2)}</td>
          <td>{call.handoff_status || '—'}</td></tr>)}</tbody></table></div>
      {items.length === 0 && <p>No simulated calls match.</p>}
      {(page > 1 || more) && <div className="phone-actions"><button className="secondary" disabled={page === 1} onClick={() => setPage(page-1)}>Previous</button>
        <span>Page {page}</span><button className="secondary" disabled={!more} onClick={() => setPage(page+1)}>Next</button></div>}
    </section>
    {detail && <div className="phone-grid">
      <section className="panel phone-panel" aria-label="Call detail"><h2>Call detail</h2>
        <p>{detail.agent} · {detail.masked_number} · {detail.direction} · simulated</p><p className="phone-hint">{detail.id}</p>
        <CallSummary call={detail} />
        <p>Billed simulation duration · {detail.billed_seconds} s. Actual charges · ₹0.</p>
        {detail.failure && <p role="status">Reason · {label(detail.failure)}</p>}
        <Citations items={detail.usage?.citations} />
        {detail.handoffs?.length ? <><h3>Staff handoff</h3>{detail.handoffs.map(item =>
          <div className="phone-actions" key={item.id}><span>{label(item.kind)} · {item.state}</span>
            {isAdmin && item.state === 'pending' && ['acknowledged', 'dismissed'].map(state =>
              <button className="secondary" key={state} onClick={() => void post(root + '/handoffs/' + item.id, { state })
                .then(() => open(detail.id), fail)}>{state === 'acknowledged' ? 'Acknowledge' : 'Dismiss'}</button>)}</div>)}</> : null}
        {detail.transcripts_enabled && <button className="secondary" onClick={() => void request<{ sequence: number; speaker: string; text: string }[]>(
          root + '/calls/' + detail.id + '/transcript').then(setTranscript, fail)}>View authorized transcript</button>}
        {transcript && <ol>{transcript.map(item => <li key={item.sequence}><strong>{item.speaker}</strong> {item.text}</li>)}</ol>}
      </section>
      <Timeline call={detail} />
    </div>}
  </>
}
