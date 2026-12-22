import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  Activity, AudioLines, BookOpen, Bot, Building2, CalendarDays, ChartNoAxesCombined, ChevronLeft,
  ChevronRight, CircleHelp, ContactRound, LayoutDashboard, LogOut, Menu, Megaphone, Phone,
  Plus, ReceiptIndianRupee, RefreshCw, Settings, X,
} from 'lucide-react'
import { ApiError, errorMessage, languageNames, post, request } from './api'
import type { Account, Agent, DashboardData, Language, Readiness } from './api'
import { VoicePlayground } from './voice/VoicePlayground'
import { KnowledgeBase, RetrievalPlayground } from './knowledge/Knowledge'
import { CallHistory, TelephonePlayground } from './telephone/Telephone'
import { AgentEditor, Billing, Campaigns, Leads } from './operations/Operations'

const pages = ['dashboard', 'agents', 'voice', 'knowledge', 'retrieval', 'telephone', 'calls', 'leads', 'billing', 'campaigns'] as const
type Page = typeof pages[number]
const screen = (): Page => pages.find(page => location.hash === '#' + page) ?? 'dashboard'
const planned = [
  ['Site Visits', CalendarDays],
  ['Analytics', ChartNoAxesCombined], ['Settings', Settings],
] as const

function Brand() {
  return <div className="brand"><div className="brand-icon"><Building2 size={20} aria-hidden="true" /></div>
    <div><strong>Yoshitha Agent</strong><span>Yoshitha Infra</span></div></div>
}

function LoginView({ onLogin }: { onLogin: (account: Account) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setError('')
    setBusy(true)
    try {
      onLogin(await post<Account>('/api/v1/auth/login', Object.fromEntries(fields)))
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return <main className="auth-shell"><section className="auth-panel" aria-labelledby="sign-in-title">
    <Brand />
    <h1 id="sign-in-title">Sign in</h1>
    <form onSubmit={submit} className="form-grid">
      <label>Workspace slug<input name="organization" autoComplete="organization" required minLength={2}
        maxLength={63} pattern="[a-z0-9][a-z0-9\-]{1,62}" /></label>
      <label>Email<input name="email" type="email" autoComplete="username" maxLength={254} required /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" maxLength={128} required /></label>
      {error && <p role="alert" className="error">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
  </section></main>
}

function AgentTable({ agents, empty, configure }: { agents: Agent[]; empty: string; configure?: (id: string) => void }) {
  if (!agents.length) return <p className="empty">{empty}</p>
  return <table className="agent-table"><thead><tr><th scope="col">Agent name</th>
    <th scope="col">Primary language</th>{configure && <th scope="col">Configuration</th>}</tr></thead><tbody>{agents.map((agent) =>
      <tr key={agent.id}><td><span className="agent-name"><Bot size={16} aria-hidden="true" />{agent.name}</span></td>
        <td>{languageNames[agent.language]}</td>{configure && <td><button className="secondary" onClick={() => configure(agent.id)}
          aria-label={`Configure ${agent.name}`}>Configure</button></td>}</tr>)}</tbody></table>
}

function StatusDot({ good }: { good: boolean }) {
  return <span aria-hidden="true" className={good ? 'status-dot good' : 'status-dot'} />
}

function DashboardView({ onExpired }: { onExpired: () => void }) {
  const [data, setData] = useState<DashboardData>()
  const [readiness, setReadiness] = useState<Readiness>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    setLoading(true)
    const init = { signal: controller.signal }
    void Promise.allSettled([
      request<DashboardData>('/api/v1/dashboard', init), request<Readiness>('/health/ready', init),
    ]).then(([summary, health]) => {
      if (controller.signal.aborted) return
      if (summary.status === 'fulfilled') setData(summary.value)
      else {
        setData(undefined)
        if (summary.reason instanceof ApiError && summary.reason.status === 401) onExpired()
        else setError(errorMessage(summary.reason))
      }
      setReadiness(health.status === 'fulfilled' ? health.value : undefined)
      setLoading(false)
    })
    return () => controller.abort()
  }, [onExpired, version])

  const metrics = [
    ['AI agents', data?.agents, Bot], ['Contacts', data?.contacts, ContactRound],
    ['Call sessions', data?.call_sessions, Phone], ['Site visits', data?.appointments, CalendarDays],
  ] as const
  const serviceStatus = (ok: boolean | undefined) => ok === undefined ? 'Unknown' : ok ? 'Ready' : 'Unavailable'

  return <>
    <div className="page-heading"><div><h1>Dashboard</h1><p>Your workspace at a glance.</p></div>
      <button className="secondary" disabled={loading} onClick={() => setVersion(version + 1)}>
        <RefreshCw size={16} aria-hidden="true" /> Refresh</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    <section aria-label="Workspace totals" className="metrics grid grid-cols-2 lg:grid-cols-4" aria-busy={loading}>
      {metrics.map(([label, value, Icon]) => <div className="metric" key={label}>
        <div className="metric-label"><Icon size={17} aria-hidden="true" />{label}</div>
        <strong>{value ?? '—'}</strong></div>)}
    </section>
    <div className="dashboard-grid">
      <section className="panel" aria-labelledby="recent-agents"><div className="panel-heading">
        <h2 id="recent-agents">Recent AI agents</h2><a className="text-link" href="#agents">View agents
          <ChevronRight size={16} aria-hidden="true" /></a></div>
        <AgentTable agents={data?.recent_agents ?? []} empty={loading ? 'Loading agents…' : data
          ? 'No agents have been configured.' : 'Agent data is unavailable.'} />
      </section>
      <section className="panel" aria-labelledby="service-status"><div className="panel-heading">
        <h2 id="service-status">System status</h2><Activity size={18} aria-hidden="true" /></div>
        <dl className="status-list">
          <div><dt>PostgreSQL</dt><dd><StatusDot good={!!readiness?.checks.postgres} />{serviceStatus(readiness?.checks.postgres)}</dd></div>
          <div><dt>Redis</dt><dd><StatusDot good={!!readiness?.checks.redis} />{serviceStatus(readiness?.checks.redis)}</dd></div>
          <div><dt>Voice providers</dt><dd>{data?.providers.stt === 'live' ? 'Live' : data?.providers.stt === 'mock' ? 'Mock' : 'Unknown'}</dd></div>
          <div><dt>Outbound calls</dt><dd>{data ? data.live_calling_enabled ? 'Enabled' : 'Disabled' : 'Unknown'}</dd></div>
        </dl>
      </section>
    </div>
  </>
}

function AgentsView({ account, onExpired }: { account: Account; onExpired: () => void }) {
  const [agents, setAgents] = useState<Agent[]>()
  const [error, setError] = useState('')
  const [formError, setFormError] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [editing, setEditing] = useState<string>()
  const [saving, setSaving] = useState(false)
  const [offset, setOffset] = useState(0)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    setAgents(undefined)
    void request<Agent[]>(`/api/v1/agents?offset=${offset}`, { signal: controller.signal }).then(setAgents, (failure) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [offset, onExpired, version])

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError('')
    setSaving(true)
    try {
      await post<Agent>('/api/v1/agents', Object.fromEntries(new FormData(event.currentTarget)))
      setShowForm(false)
      setOffset(0)
      setVersion(version + 1)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setFormError(errorMessage(failure))
    } finally {
      setSaving(false)
    }
  }

  return <><div className="page-heading"><div><h1>AI Agents</h1>
    <p>Configure agent languages, voice, approved project scope, and staff requests.</p></div>
    {account.role === 'admin' && !showForm && <button className="primary" onClick={() => { setFormError(''); setShowForm(true) }}>
      <Plus size={17} aria-hidden="true" /> New agent</button>}</div>
    {showForm && <section className="panel form-panel" aria-labelledby="new-agent-title">
      <h2 id="new-agent-title">New agent</h2><form className="form-grid" onSubmit={create}>
        <label>Agent name<input name="name" required minLength={2} maxLength={100} /></label>
        <label>Primary language<select name="language" defaultValue={'te-IN' satisfies Language}>
          {Object.entries(languageNames).map(([code, label]) => <option key={code} value={code}>{label}</option>)}</select></label>
        {formError && <p role="alert" className="error">{formError}</p>}
        <div className="flex flex-wrap gap-3"><button className="primary" disabled={saving}>{saving ? 'Saving…' : 'Create agent'}</button>
          <button className="secondary" type="button" disabled={saving} onClick={() => setShowForm(false)}>Cancel</button></div>
      </form></section>}
    {editing && <AgentEditor key={editing} id={editing} onExpired={onExpired} onClose={() => setEditing(undefined)}
      onSaved={() => { setEditing(undefined); setVersion(version + 1) }} />}
    <section className="panel" aria-labelledby="configured-agents"><div className="panel-heading">
      <h2 id="configured-agents">Configured agents</h2></div>
      {error ? <div className="empty"><p role="alert" className="error">{error}</p>
        <button className="secondary" onClick={() => setVersion(version + 1)}>Try again</button></div> :
        <AgentTable agents={agents ?? []} configure={account.role === 'admin' ? setEditing : undefined}
          empty={agents ? 'No agents on this page.' : 'Loading agents…'} />}
      {(offset > 0 || agents?.length === 50) && <div className="pagination" aria-label="Agent pages">
        <button className="secondary" disabled={!offset} onClick={() => setOffset(offset - 50)}>
          <ChevronLeft size={16} aria-hidden="true" /> Previous</button>
        <button className="secondary" disabled={agents?.length !== 50} onClick={() => setOffset(offset + 50)}>
          Next <ChevronRight size={16} aria-hidden="true" /></button></div>}
    </section>
  </>
}

function Shell({ page, account, children, signOut, signingOut }: {
  page: Page; account: Account; children: ReactNode; signOut: () => void; signingOut: boolean;
}) {
  const [menu, setMenu] = useState(false)
  return <div className="workspace">
    <a className="skip-link" href="#workspace-main" onClick={(event) => {
      event.preventDefault(); document.getElementById('workspace-main')?.focus()
    }}>Skip to content</a>
    <aside className="sidebar">
      <div className="sidebar-head"><Brand /><button className="menu-toggle" aria-label="Workspace menu"
        aria-expanded={menu} aria-controls="workspace-navigation" onClick={() => setMenu(!menu)}>
        {menu ? <X size={22} /> : <Menu size={22} />}</button></div>
      <nav id="workspace-navigation" aria-label="Workspace" className={menu ? 'navigation expanded' : 'navigation'}>
        {([['dashboard', 'Dashboard', LayoutDashboard], ['agents', 'AI Agents', Bot],
          ['voice', 'Voice Playground', AudioLines], ['telephone', 'Telephony Playground', Phone],
          ['calls', 'Call History', Activity]] as const).map(([id, label, Icon]) =>
          <a key={id} className="nav-item" href={`#${id}`} aria-current={page === id ? 'page' : undefined}
            onClick={() => setMenu(false)}><Icon size={18} aria-hidden="true" />{label}</a>)}
        {account.role === 'admin' && ([['knowledge', 'Knowledge Base', BookOpen],
          ['retrieval', 'Retrieval Playground', Activity], ['leads', 'Contacts and Leads', ContactRound],
          ['campaigns', 'Campaigns', Megaphone], ['billing', 'Usage and Billing', ReceiptIndianRupee]] as const).map(([id, label, Icon]) =>
          <a key={id} className="nav-item" href={'#' + id} aria-current={page === id ? 'page' : undefined}
            onClick={() => setMenu(false)}><Icon size={18} aria-hidden="true" />{label}</a>)}
        <div className="planned-heading">Planned features</div>
        <ul>{planned.map(([label, Icon]) => <li className="nav-item planned" key={label}>
          <Icon size={17} aria-hidden="true" />{label}</li>)}</ul>
      </nav>
      <div className="sidebar-foot"><CircleHelp size={16} aria-hidden="true" /> Development workspace</div>
    </aside>
    <div className="workspace-body"><header className="topbar"><div className="workspace-name">
      <Building2 size={17} aria-hidden="true" /><span>{account.organization}</span></div>
      <div className="account-actions"><span className="role">{account.role}</span>
        <button className="sign-out" disabled={signingOut} onClick={signOut}>
          <LogOut size={17} aria-hidden="true" /> <span>{signingOut ? 'Signing out…' : 'Sign out'}</span></button></div>
    </header><main id="workspace-main" className="content" tabIndex={-1}>{children}</main></div>
  </div>
}

export function App() {
  const [account, setAccount] = useState<Account | null>()
  const [error, setError] = useState('')
  const [page, setPage] = useState(screen)
  const [attempt, setAttempt] = useState(0)
  const [signingOut, setSigningOut] = useState(false)
  const [expire] = useState(() => () => setAccount(null))

  useEffect(() => {
    const controller = new AbortController()
    void request<Account>('/api/v1/auth/me', { signal: controller.signal }).then(setAccount, (failure) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) setAccount(null)
      else setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [attempt])

  useEffect(() => {
    const changePage = () => setPage(screen())
    window.addEventListener('hashchange', changePage)
    return () => window.removeEventListener('hashchange', changePage)
  }, [])

  async function signOut() {
    setError('')
    setSigningOut(true)
    try {
      await post<void>('/api/v1/auth/logout')
      location.hash = 'dashboard'
      setAccount(null)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setSigningOut(false)
    }
  }

  if (account === undefined) return <main className="auth-shell"><section className="auth-panel">
    <Brand />{error ? <><p className="error" role="alert">{error}</p>
      <button className="secondary" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Try again</button></>
      : <p role="status">Connecting to your workspace…</p>}</section></main>
  if (account === null) return <LoginView onLogin={setAccount} />
  return <Shell page={page} account={account} signOut={signOut} signingOut={signingOut}>
    {error && <p role="alert" className="error">{error}</p>}
    {page === 'agents' ? <AgentsView account={account} onExpired={expire} /> : page === 'voice'
      ? <VoicePlayground onExpired={expire} /> : page === 'knowledge' || page === 'retrieval'
      ? account.role !== 'admin' ? <p role="alert">Administrator access required.</p>
        : page === 'knowledge' ? <KnowledgeBase onExpired={expire} /> : <RetrievalPlayground onExpired={expire} />
      : page === 'telephone' ? <TelephonePlayground onExpired={expire} isAdmin={account.role === 'admin'} />
      : page === 'calls' ? <CallHistory onExpired={expire} isAdmin={account.role === 'admin'} />
      : page === 'leads' || page === 'billing' || page === 'campaigns' ? account.role !== 'admin' ? <p role="alert">Administrator access required.</p>
        : page === 'leads' ? <Leads onExpired={expire} /> : page === 'campaigns' ? <Campaigns onExpired={expire} /> : <Billing onExpired={expire} />
      : <DashboardView onExpired={expire} />}
  </Shell>
}
