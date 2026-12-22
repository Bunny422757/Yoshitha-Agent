import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, errorMessage, languageNames, post, request } from '../api'
import type { Agent, Language } from '../api'
import './operations.css'

type Project = { id: string; name: string }
type Provider = { id: string; active: boolean; configured: boolean; voices: string[] }
type Configuration = {
  role: string; tone: string; objective: string; instructions: string; supported_languages: Language[];
  voice_provider: string; voice: string | null; pace: number; collection: string[]; actions: string[];
  duration_seconds: number | null; spending_limit_inr: string | null;
}
type AgentSettings = Omit<Agent, 'id'> & { active: boolean; configuration: Configuration; project_id: string | null }
type FailureHandler = { onExpired: () => void }
const roles = { enquiries: 'Property enquiries', qualification: 'Lead qualification', site_visits: 'Site visits',
  follow_up: 'Follow-up', reminders: 'Reminders', support: 'Customer support' }
const actions = { callback_requested: 'Request callback', site_visit_requested: 'Request site visit',
  human_assistance_requested: 'Request staff assistance' }
const fields = { budget: 'Budget', location: 'Location', property: 'Property type' }
const languages = Object.entries(languageNames)

function handle(error: unknown, onExpired: () => void, setError: (message: string) => void) {
  if (error instanceof ApiError && error.status === 401) onExpired()
  else setError(errorMessage(error))
}

function Choices({ name, items, chosen }: { name: string; items: Record<string, string>; chosen: string[] }) {
  return <fieldset className="operation-choices"><legend>{name}</legend>{Object.entries(items).map(([id, title]) =>
    <label key={id}><input type="checkbox" name={name} value={id} defaultChecked={chosen.includes(id)} />{title}</label>)}</fieldset>
}

export function AgentEditor({ id, onClose, onSaved, onExpired }: FailureHandler & {
  id: string; onClose: () => void; onSaved: () => void
}) {
  const [record, setRecord] = useState<AgentSettings>()
  const [projects, setProjects] = useState<Project[]>([])
  const [providers, setProviders] = useState<Provider[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const path = `/api/v1/agents/${id}/configuration`
  useEffect(() => {
    const controller = new AbortController()
    const init = { signal: controller.signal }
    void Promise.all([request<AgentSettings>(path, init), request<Project[]>('/api/v1/knowledge/projects', init),
      request<Provider[]>('/api/v1/voice-providers', init)]).then(([profile, inventory, catalog]) => {
      setRecord(profile); setProjects(inventory); setProviders(catalog)
    }, failure => { if (!controller.signal.aborted) handle(failure, onExpired, setError) })
    return () => controller.abort()
  }, [path, onExpired])
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    setBusy(true); setError('')
    try {
      await post(path, {
        name: data.get('name'), language: data.get('language'), project_id: data.get('project') || null,
        active: data.get('active') === 'on',
        configuration: { role: data.get('role'), tone: data.get('tone'), objective: data.get('objective'),
          instructions: data.get('instructions'), supported_languages: data.getAll('Supported languages'),
          voice_provider: data.get('provider'), voice: data.get('voice') || null, pace: Number(data.get('pace')),
          collection: data.getAll('Qualification fields'), actions: data.getAll('Permitted staff requests'),
          duration_seconds: data.get('duration') ? Number(data.get('duration')) : null,
          spending_limit_inr: data.get('budget') || null },
      })
      onSaved()
    } catch (failure) { handle(failure, onExpired, setError) }
    finally { setBusy(false) }
  }
  const profile = record?.configuration
  const voices = providers.find(item => item.active)?.voices ?? []
  return <section className="panel form-panel">
    <h2>Agent configuration</h2>
    {error && <p role="alert" className="error">{error}</p>}
    {record && profile ? <form className="form-grid operations-form" onSubmit={save}>
      <label>Agent name<input name="name" required minLength={2} maxLength={100} defaultValue={record.name} /></label>
      <label>Role<select name="role" defaultValue={profile.role}>
        {Object.entries(roles).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
      <label>Primary language<select name="language" defaultValue={record.language}>
        {languages.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
      <label>Tone<select name="tone" defaultValue={profile.tone}><option value="professional">Professional</option>
        <option value="warm">Warm</option></select></label>
      <label className="operations-wide">Business objective<input name="objective" maxLength={240} defaultValue={profile.objective} /></label>
      <label className="operations-wide">Administrator brief<textarea name="instructions" maxLength={1500} rows={4}
        defaultValue={profile.instructions} /><span className="voice-hint">Review notes. Qualification fields and permitted actions control the conversation.</span></label>
      <label>Voice provider<select name="provider" defaultValue={profile.voice_provider}>
        <option value="workspace">Workspace provider</option>
        {providers.filter(provider => ['mock', 'sarvam'].includes(provider.id)).map(provider =>
          <option value={provider.id} key={provider.id}>{provider.id === 'mock' ? 'Mock' : 'Sarvam'}{provider.active ? '' : ' (inactive)'}</option>)}
      </select></label>
      <label>Voice profile<select name="voice" defaultValue={profile.voice ?? ''}>
        <option value="">Session voice</option>
        {profile.voice && !voices.includes(profile.voice) && <option>{profile.voice}</option>}
        {voices.map(voice => <option key={voice}>{voice}</option>)}</select></label>
      <label>Speaking pace<input name="pace" type="number" min=".5" max="2" step=".01" required defaultValue={profile.pace} /></label>
      <label>Project scope<select name="project" defaultValue={record.project_id ?? ''}><option value="">Workspace knowledge</option>
        {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
      <label>Session limit in seconds<input name="duration" type="number" min="15" max="1200" defaultValue={profile.duration_seconds ?? ''} /></label>
      <label>Session spending limit (₹)<input name="budget" type="number" min=".001" max="100" step=".001" defaultValue={profile.spending_limit_inr ?? ''} /></label>
      <Choices name="Supported languages" items={languageNames} chosen={profile.supported_languages} />
      <Choices name="Qualification fields" items={fields} chosen={profile.collection} />
      <Choices name="Permitted staff requests" items={actions} chosen={profile.actions} />
      <label className="operation-check"><input type="checkbox" name="active" defaultChecked={record.active} /> Allow this agent in sessions</label>
      <div className="operations-wide flex flex-wrap gap-3"><button className="primary" disabled={busy}>Save configuration</button>
        <button className="secondary" type="button" onClick={onClose}>Cancel</button></div>
    </form> : <button className="secondary" type="button" onClick={onClose}>Close configuration</button>}
  </section>
}

type Receipt = { id: string; status: string; name: string; masked_phone: string; source: string;
  external_id: string; language: Language; call_id: string | null; created_at: string }
const statuses: Record<string, string> = { queued: 'Queued for simulation', stored: 'Stored', consent_required: 'Consent required',
  contact_suppressed: 'Suppressed', outside_permitted_hours: 'Outside calling hours', call_pending: 'Call already active',
  dispatch_unavailable: 'Dispatch unavailable' }

export function Leads({ onExpired }: FailureHandler) {
  const [agents, setAgents] = useState<Agent[]>([])
  const [receipts, setReceipts] = useState<Receipt[]>([])
  const [error, setError] = useState('')
  const [latest, setLatest] = useState<Receipt>()
  const [busy, setBusy] = useState(false)
  const [key, setKey] = useState(() => crypto.randomUUID())
  useEffect(() => {
    const controller = new AbortController()
    const init = { signal: controller.signal }
    void Promise.all([request<Agent[]>('/api/v1/agents', init), request<Receipt[]>('/api/v1/leads', init)])
      .then(([items, events]) => { setAgents(items); setReceipts(events) },
        failure => { if (!controller.signal.aborted) handle(failure, onExpired, setError) })
    return () => controller.abort()
  }, [onExpired])

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    setBusy(true); setError(''); setLatest(undefined)
    try {
      const result = await post<Receipt>('/api/v1/leads/preview', {
        name: data.get('name'), phone_e164: data.get('phone'), agent_id: data.get('agent'),
        language: data.get('language'), budget_inr: data.get('budget') || null, location: data.get('location') || null,
        consent_evidence: data.get('evidence') || null, source: 'playground', external_id: key, idempotency_key: key,
        queue_simulation: data.get('simulate') === 'on',
      })
      setLatest(result); setReceipts(current => [result, ...current.filter(item => item.id !== result.id)].slice(0, 50))
      setKey(crypto.randomUUID())
    } catch (failure) { handle(failure, onExpired, setError) }
    finally { setBusy(false) }
  }
  return <>
    <div className="page-heading"><div><h1>Contacts and Leads</h1><p>Review intake receipts and test the webhook workflow with fictional contacts.</p></div></div>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="panel form-panel"><h2>Lead intake playground</h2>
      <p className="voice-hint">Use a reserved number from +1 202 555 0100 to 0199. Seed contacts in Telephony Playground to test verified consent and queue a simulated call.</p>
      <form className="form-grid operations-form" onSubmit={send}>
        <label>Lead name<input name="name" required minLength={2} maxLength={120} /></label>
        <label>Fictional phone number<input name="phone" type="tel" required pattern="\+120255501[0-9]{2}" placeholder="+12025550100" /></label>
        <label>Agent<select name="agent" required><option value="">Select agent</option>
          {agents.map(agent => <option value={agent.id} key={agent.id}>{agent.name}</option>)}</select></label>
        <label>Preferred language<select name="language">{languages.map(([id, name]) => <option value={id} key={id}>{name}</option>)}</select></label>
        <label>Budget (₹)<input type="number" name="budget" min="1" step=".01" /></label>
        <label>Preferred location<input name="location" maxLength={120} /></label>
        <label>Consent evidence reference<input name="evidence" maxLength={100} placeholder="synthetic_playground" /></label>
        <label className="operation-check"><input name="simulate" type="checkbox" /> Queue if the contact is eligible</label>
        <button className="primary" disabled={busy || agents.length === 0}>Submit test lead</button>
      </form>
      {latest && <p role="status" className="voice-notice">HTTP 202 · {statuses[latest.status]}{latest.call_id && <> · <a href="#calls">View call history</a></>}</p>}
    </section>
    <section className="panel"><div className="panel-heading"><h2>Latest intake receipts</h2></div>
      {receipts.length ? <ul className="operation-list">{receipts.map(item => <li key={item.id}>
        <div><strong>{item.name}</strong><span>{item.masked_phone} · {languageNames[item.language]} · {item.source}</span></div>
        <div><strong>{statuses[item.status] ?? item.status}</strong><span>{new Date(item.created_at).toLocaleString('en-IN')}</span></div>
      </li>)}</ul> : <p className="empty">No leads have been received.</p>}
    </section>
  </>
}

type Usage = { attempted: number; connected: number; connected_seconds: number; billed_seconds: number;
  estimated_month_inr: string; estimated_today_inr: string; reserved_inr: string; actual_inr: string; estimated_cost_per_minute_inr: string | null }
type Projection = { selling_rate_inr: string; variable_cost_per_minute_inr: string; all_in_cost_per_minute_inr: string;
  contribution_margin_percent: string; billable_minutes: string; connected_minutes: string; meets_variable_cost_target: boolean }

export function Billing({ onExpired }: FailureHandler) {
  const [usage, setUsage] = useState<Usage>()
  const [result, setResult] = useState<Projection>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    void request<Usage>('/api/v1/billing/summary', { signal: controller.signal }).then(setUsage,
      failure => { if (!controller.signal.aborted) handle(failure, onExpired, setError) })
    return () => controller.abort()
  }, [onExpired])
  async function estimate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const data = Object.fromEntries(new FormData(event.currentTarget))
      setResult(await post<Projection>('/api/v1/billing/project', data))
    } catch (failure) { handle(failure, onExpired, setError) }
    finally { setBusy(false) }
  }
  return <>
    <div className="page-heading"><div><h1>Usage and Billing</h1><p>Workspace call estimates and ₹2-per-minute projections.</p></div></div>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="panel form-panel"><h2>This month · simulated calls</h2>
      {usage ? <dl className="status-list">
        <div><dt>Attempts / connected</dt><dd>{usage.attempted} / {usage.connected}</dd></div>
        <div><dt>Connected / billed seconds</dt><dd>{usage.connected_seconds} / {usage.billed_seconds}</dd></div>
        <div><dt>Estimated today / this month</dt><dd>₹{usage.estimated_today_inr} / ₹{usage.estimated_month_inr}</dd></div>
        <div><dt>Estimated per connected minute</dt><dd>{usage.estimated_cost_per_minute_inr ? `₹${usage.estimated_cost_per_minute_inr}` : '—'}</dd></div>
        <div><dt>Reserved / provider charges</dt><dd>₹{usage.reserved_inr} / ₹{usage.actual_inr}</dd></div>
      </dl> : <p>Loading usage…</p>}
    </section>
    <section className="panel form-panel"><h2>Commercial cost projection</h2>
      <form className="form-grid operations-form" onSubmit={estimate}>
        {([
          ['attempts', 'Monthly attempts', 1000, '1', '1', '1000000'],
          ['answer_rate', 'Answered share', .65, '.001', '.001', '1'],
          ['connected_seconds', 'Average connected seconds', 60, '1', '1', '3600'],
          ['pulse_seconds', 'Carrier billing pulse (seconds)', 30, '1', '1', '60'],
          ['stt_seconds_per_minute', 'Billed recognition seconds per minute', 25, '.01', '0', '60'],
          ['tts_characters_per_minute', 'Synthesized characters per minute', 240, '1', '0', '10000'],
          ['provider_overage_ratio', 'Speech retry and failure allowance', 0, '.01', '0', '2'],
          ['monthly_number_rental', 'Monthly number rent (₹)', 200, '.01', '0', '100000'],
        ] as const).map(([name, title, value, step, min, max]) =>
          <label key={name}>{title}<input name={name} type="number" required defaultValue={value} step={step} min={min} max={max} /></label>)}
        <button className="primary" disabled={busy}>Calculate projection</button>
      </form>
      {result && <dl className="status-list" aria-label="Cost projection">
        <div><dt>Selling price</dt><dd>₹{result.selling_rate_inr}/min</dd></div>
        <div><dt>Variable cost / all-in with rent and tax</dt><dd>₹{result.variable_cost_per_minute_inr} / ₹{result.all_in_cost_per_minute_inr} per min</dd></div>
        <div><dt>Contribution margin before fixed expenses and taxes</dt><dd>{result.contribution_margin_percent}%</dd></div>
        <div><dt>Connected / billed minutes</dt><dd>{result.connected_minutes} / {result.billable_minutes}</dd></div>
      </dl>}
    </section>
  </>
}

type Campaign = { id: string; name: string; status: string; planned: number; queued_total: number; finished: number;
  estimated_inr: string; skipped: number; schedule: string | null }
type CampaignOptions = { agents: Agent[]; contacts: { id: string; name: string; masked_number: string }[] }
const campaignActions: Record<string, string[]> = { draft: ['start', 'stop'], scheduled: ['pause', 'stop'], paused: ['resume', 'stop'] }

export function Campaigns({ onExpired }: FailureHandler) {
  const [options, setOptions] = useState<CampaignOptions>()
  const [items, setItems] = useState<Campaign[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const init = { signal: controller.signal }
    void Promise.all([request<CampaignOptions>('/api/v1/telephony/options', init), request<Campaign[]>('/api/v1/campaigns', init)])
      .then(([data, campaigns]) => { setOptions(data); setItems(campaigns) },
        failure => { if (!controller.signal.aborted) handle(failure, onExpired, setError) })
    return () => controller.abort()
  }, [onExpired, version])
  async function run(path: string, data: object) {
    setBusy(true); setError('')
    try { await post(path, data); setVersion(current => current + 1) }
    catch (failure) { handle(failure, onExpired, setError) }
    finally { setBusy(false) }
  }
  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const start = String(data.get('start') || '')
    void run('/api/v1/campaigns', { name: data.get('name'), agent_id: data.get('agent'),
      contacts: data.getAll('contacts'), language: data.get('language'), start_at: start ? new Date(start).toISOString() : null,
      attempts_per_hour: Number(data.get('pace')), spending_limit_inr: data.get('budget'), scenario: data.get('scenario') })
  }
  return <>
    <div className="page-heading"><div><h1>Campaigns</h1><p>Schedule batches of simulated calls to consented fictional contacts.</p></div>
      <button className="secondary" disabled={busy} onClick={() => setVersion(version + 1)}>Refresh campaigns</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="panel form-panel"><h2>New campaign</h2>
      <form className="form-grid operations-form" onSubmit={create}>
        <label>Campaign name<input name="name" minLength={2} maxLength={120} required /></label>
        <label>Agent<select name="agent" required><option value="">Select agent</option>
          {options?.agents.map(agent => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label>
        <label>Language<select name="language">{languages.map(([id, label]) => <option value={id} key={id}>{label}</option>)}</select></label>
        <label>Start time (local)<input name="start" type="datetime-local" /></label>
        <label>Attempt limit per hour<input type="number" name="pace" min="30" max="300" defaultValue="120" required /></label>
        <label>Campaign spending cap (₹)<input type="number" name="budget" min=".01" max="1000" step=".01" defaultValue="25" required /></label>
        <label>Simulation outcome<select name="scenario"><option value="unanswered">Unanswered</option><option value="busy">Busy</option><option value="answered">Answered</option></select></label>
        <label>Fictional contacts<select name="contacts" required multiple size={4}>
          {options?.contacts.map(contact => <option key={contact.id} value={contact.id}>{contact.name} · {contact.masked_number}</option>)}
        </select></label>
        {!options?.contacts.length && <p className="operations-wide voice-hint">Seed fictional contacts in <a href="#telephone">Telephony Playground</a>.</p>}
        <button className="primary" disabled={busy || !options?.agents.length || !options.contacts.length}>Create campaign</button>
      </form>
    </section>
    <section className="panel"><div className="panel-heading"><h2>Campaign progress</h2></div>
      {items.length ? <ul className="operation-list">{items.map(item => <li key={item.id}>
        <div><strong>{item.name}</strong><span>{item.status} · {item.finished} of {item.queued_total} queued attempts finished · {item.skipped} skipped</span>
          <span>Estimated cost ₹{item.estimated_inr} · {item.planned} planned</span></div>
        <div><section className="flex flex-wrap gap-2" aria-label={`Manage ${item.name}`}>
          {campaignActions[item.status]?.map(action => <button className="secondary" type="button" key={action} disabled={busy}
            onClick={() => void run(`/api/v1/campaigns/${item.id}/command`, { action })}>{action[0]!.toUpperCase() + action.slice(1)}</button>)}
        </section></div></li>)}</ul> : <p className="empty">No campaigns configured.</p>}
    </section>
  </>
}
