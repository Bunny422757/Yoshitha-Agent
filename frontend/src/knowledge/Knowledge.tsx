import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, errorMessage, languageNames, post, request } from '../api'
import type { Language } from '../api'
import './knowledge.css'

const root = '/api/v1/knowledge'
const states = ['draft', 'pending_review', 'approved', 'rejected', 'archived']
const kinds = ['price', 'availability', 'dimensions', 'payments', 'offer', 'project_status', 'appointment', 'approval']
const label = (value: string) => value.replaceAll('_', ' ')
const stamp = (value: string | null) => value ? new Date(value).toLocaleString() : '—'
const transitions: Record<string, string[]> = {
  draft: ['pending_review', 'archived'], pending_review: ['approved', 'rejected', 'archived'],
  approved: ['archived'], rejected: ['draft', 'archived'], archived: [],
}
type Project = { id: string; name: string; region: string; aliases: string[]; verified_at: string | null; document_id: string | null; metadata: Record<string, string> }
type Source = { id: string; label: string; kind: string; locator: string; active: boolean; last_seen_at: string }
type Doc = { id: string; source_id: string | null; title: string; project_id: string | null; version: number; status: string; processing: string; error_note: string | null; retrieved_at: string; verified_at: string | null }
type Detail = Doc & { content: string; extracted: Record<string, unknown>; reviews: { action: string; reason: string; created_at: string }[] }
type Fact = { id: string; project_id: string; kind: string; value: string; status: string; valid_from: string; valid_until: string; verified_at: string | null }
type Overview = { sources: number; states: Record<string, number>; chunks: number; embedded_chunks: number; latest_review: string | null; embedding: string | null }
type Scan = { documents: { url: string; title: string; project: string | null; processing: string }[]; failures: { url: string; reason: string }[]; created: number; chunks: number; projects: string[]; robots_status: number; sitemaps: number }
export type Citation = { document_id: string; title: string; heading?: string; url: string | null; version: number; verified_at: string | null; valid_until?: string }
type Hit = Citation & { chunk_id: string; status: string; excerpt: string; lexical_score: number | null; semantic_score: number | null; fusion_score: number }
type SearchResult = { answer: string; outcome: string; mode: string; topic: string | null; latency_ms: number; context_project_id: string | null; projects: Project[]; citations: Citation[]; hits: Hit[]; semantic_available: boolean }
type Tabs = 'Documents' | 'Website sources' | 'Projects' | 'Verified facts'
const formValue = (form: FormData, key: string) => String(form.get(key) || '')
const toIso = (value: string) => new Date(value).toISOString()

export function CitationLink({ citation }: { citation: Citation }) {
  const url = citation.url && /^https:\/\/www\.yoshithainfra\.in\//i.test(citation.url) ? citation.url : null
  return url ? <a href={url} target="_blank" rel="noreferrer">{citation.title}</a> : <span>{citation.title}</span>
}

function ProjectSelect({ projects, name = 'project', value, required = false }: {
  projects: Project[]; name?: string; value?: string | null; required?: boolean
}) {
  return <select name={name} required={required} defaultValue={value ?? ''}>
    <option value="">{required ? 'Select a project' : 'No project selected'}</option>
    {projects.map(project => <option value={project.id} key={project.id}>{project.name}</option>)}
  </select>
}

export function KnowledgeBase({ onExpired }: { onExpired: () => void }) {
  const [tab, setTab] = useState<Tabs>('Documents')
  const [counts, setCounts] = useState<Overview>()
  const [sources, setSources] = useState<Source[]>([])
  const [projects, setProjects] = useState<Project[]>([])
  const [docs, setDocs] = useState<Doc[]>([])
  const [approvedDocs, setApprovedDocs] = useState<Doc[]>([])
  const [facts, setFacts] = useState<Fact[]>([])
  const [detail, setDetail] = useState<Detail>()
  const [versions, setVersions] = useState<Doc[]>([])
  const [scan, setScan] = useState<Scan>()
  const [project, setProject] = useState<Project>()
  const [editingProject, setEditingProject] = useState(false)
  const [filter, setFilter] = useState('')
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [reason, setReason] = useState('')

  function fail(failure: unknown) {
    if (failure instanceof ApiError && failure.status === 401) onExpired()
    else setError(errorMessage(failure))
  }
  function list(q = query, status = filter, start = offset) {
    return request<Doc[]>(root + '/documents?' + new URLSearchParams({ q, status, offset: String(start) }))
  }
  async function refresh(q = query, status = filter, start = offset) {
    const [summary, allSources, allProjects, allDocs, approved, allFacts] = await Promise.all([
      request<Overview>(root + '/overview'), request<Source[]>(root + '/sources'), request<Project[]>(root + '/projects'),
      list(q, status, start), list('', 'approved', 0), request<Fact[]>(root + '/facts'),
    ])
    setCounts(summary); setSources(allSources); setProjects(allProjects); setDocs(allDocs); setApprovedDocs(approved); setFacts(allFacts)
  }
  useEffect(() => {
    void refresh().catch(fail)
    // The filter and paging actions explicitly refresh the list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onExpired])

  async function open(id: string) {
    const next = await request<Detail>(root + '/documents/' + id)
    setDetail(next); setReason('')
    setVersions(next.source_id ? await request<Doc[]>(root + '/documents?source_id=' + next.source_id) : [])
  }
  async function act(action: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('')
    try { await action() } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const file = data.get('file')
    if (!(file instanceof File) || !file.size) return
    void act(async () => {
      const params = new URLSearchParams()
      if (formValue(data, 'project')) params.set('project_id', formValue(data, 'project'))
      const result = await request<{ document: Doc; created: boolean }>(root + '/documents/upload?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Document-Name': encodeURIComponent(file.name) }, body: file,
      })
      form.reset()
      setNotice(result.created ? 'Upload recorded. Review the extracted content before approval.' : 'An identical upload already exists.')
      await refresh(); await open(result.document.id)
    })
  }

  return <>
    <div className="page-heading"><div><h1>Knowledge Base</h1><p>Review Yoshitha Infra sources and verified property details before they reach the voice assistant.</p></div>
      <a className="secondary knowledge-link" href="#retrieval">Retrieval Playground</a></div>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && <p role="status">Working on your request…</p>}
    {notice && <p role="status">{notice}</p>}
    <div className="knowledge-summary">
      <div className="panel"><span>Sources</span><strong>{counts?.sources ?? '—'}</strong></div>
      <div className="panel"><span>Pending review</span><strong>{counts ? (counts.states.pending_review ?? 0) : '—'}</strong></div>
      <div className="panel"><span>Approved documents</span><strong>{counts ? (counts.states.approved ?? 0) : '—'}</strong></div>
      <div className="panel"><span>Indexed chunks</span><strong>{counts?.chunks ?? '—'}</strong></div>
    </div>
    <p className="knowledge-freshness">Latest approval {stamp(counts?.latest_review ?? null)} · {counts?.embedding ? `Local embeddings available · ${counts.embedded_chunks} embedded chunks` : 'Lexical mode · local embedding model unavailable'}</p>
    <nav className="knowledge-tabs" aria-label="Knowledge Base sections">{(['Documents', 'Website sources', 'Projects', 'Verified facts'] as const).map(name =>
      <button key={name} className="secondary" aria-pressed={tab === name} onClick={() => setTab(name)}>{name}</button>)}</nav>
    {tab === 'Documents' && <>
      <section className="panel knowledge-panel"><h2>Upload a document</h2>
        <form className="knowledge-form" onSubmit={upload}>
          <label>File <input name="file" type="file" accept=".pdf,.docx,.txt,.csv,.xlsx" required /></label>
          <label>Project <ProjectSelect projects={projects} /></label><button className="primary" disabled={busy}>Upload for review</button>
        </form><p className="knowledge-hint">PDF, DOCX, TXT, CSV or XLSX. Up to 8 MiB.</p>
      </section>
      <section className="panel knowledge-panel"><h2>Documents</h2>
        <form className="knowledge-form" onSubmit={event => {
          event.preventDefault(); setOffset(0); void act(async () => setDocs(await list(query, filter, 0)))
        }}><label>Search titles <input value={query} onChange={e => setQuery(e.target.value)} /></label>
          <label>Review status <select value={filter} onChange={e => setFilter(e.target.value)}><option value="">All states</option>
            {states.map(state => <option key={state} value={state}>{label(state)}</option>)}</select></label>
          <button className="secondary" disabled={busy}>Apply filters</button></form>
        <div className="knowledge-table"><table><thead><tr><th>Document</th><th>Version</th><th>Processing</th><th>Review</th><th>Retrieved</th></tr></thead>
          <tbody>{docs.map(doc => <tr key={doc.id}><td><button className="knowledge-text-button" disabled={busy} onClick={() => void act(() => open(doc.id))}>{doc.title}</button></td>
            <td>{doc.version}</td><td>{label(doc.processing)}</td><td>{label(doc.status)}</td><td>{stamp(doc.retrieved_at)}</td></tr>)}</tbody></table></div>
        {!docs.length && <p>No documents match the filter.</p>}
        {(docs.length === 75 || offset > 0) && <div className="knowledge-actions">
          {offset > 0 && <button className="secondary" disabled={busy} onClick={() => void act(async () => { setDocs(await list(query, filter, offset - 75)); setOffset(offset - 75) })}>Previous</button>}
          {docs.length === 75 && <button className="secondary" disabled={busy} onClick={() => void act(async () => { setDocs(await list(query, filter, offset + 75)); setOffset(offset + 75) })}>Next</button>}
        </div>}
      </section>
      {detail && <section className="panel knowledge-panel" aria-label="Document preview"><h2>{detail.title}</h2>
        <p>Version {detail.version} · {label(detail.status)} · {label(detail.processing)} · Verified {stamp(detail.verified_at)}</p>
        {detail.error_note && <p role="status">{detail.error_note}</p>}
        <pre className="knowledge-excerpt">{detail.content || 'No extracted text.'}</pre>
        {Object.keys(detail.extracted).length > 0 && <details><summary>Source metadata</summary><pre className="knowledge-excerpt">{JSON.stringify(detail.extracted, null, 2)}</pre></details>}
        {versions.length > 0 && <details><summary>Version history ({versions.length})</summary>
          {versions.map(item => <p key={item.id}><button className="knowledge-text-button" disabled={busy} onClick={() => void act(() => open(item.id))}>Version {item.version} · {label(item.status)} · {stamp(item.retrieved_at)}</button></p>)}</details>}
        {detail.reviews.length > 0 && <details><summary>Review history</summary>{detail.reviews.map((item, i) =>
          <p key={i}>{label(item.action)} · {stamp(item.created_at)}{item.reason && ` · ${item.reason}`}</p>)}</details>}
        {detail.processing !== 'deleted' && <>
          <div className="knowledge-actions"><label>Review note <input value={reason} maxLength={300} onChange={event => setReason(event.target.value)} /></label>
            {transitions[detail.status]?.map(status => <button key={status} className="secondary" disabled={busy || (status === 'approved' && detail.processing !== 'ready')}
              onClick={() => void act(async () => {
                await post(root + `/documents/${detail.id}/review`, { status, reason }); await refresh(); await open(detail.id)
              })}>{({ pending_review: 'Submit for review', approved: 'Approve document', rejected: 'Reject document', draft: 'Return to draft', archived: 'Archive document' } as Record<string, string>)[status]}</button>)}
            {detail.processing === 'ready' && <button className="secondary" disabled={busy} onClick={() => void act(async () => {
              const result = await post<{ chunks: number }>(root + `/documents/${detail.id}/reindex`)
              setNotice(`Indexed ${result.chunks} chunks.`); await refresh()
            })}>Re-index document</button>}
          </div>
          <details key={detail.id}><summary>Correct extracted content</summary>
            <form className="knowledge-form knowledge-editor" onSubmit={event => {
              event.preventDefault(); const data = new FormData(event.currentTarget)
              void act(async () => {
                const result = await post<{ document: Doc }>(root + `/documents/${detail.id}/edit`, {
                  title: formValue(data, 'title'), content: formValue(data, 'content'), project_id: formValue(data, 'project') || null,
                })
                await refresh(); await open(result.document.id)
              })
            }}><label>Title <input name="title" defaultValue={detail.title} maxLength={200} required /></label>
              <label>Project <ProjectSelect projects={projects} value={detail.project_id} /></label>
              <label>Extracted content <textarea name="content" rows={8} defaultValue={detail.content} maxLength={120000} required /></label>
              <button className="primary" disabled={busy}>Save draft version</button></form>
          </details>
          <details><summary>Delete document content</summary><p>This removes extracted text and chunks and archives related facts.</p>
            <button className="secondary" disabled={busy} onClick={() => void act(async () => {
              await post(root + `/documents/${detail.id}/delete`); await refresh(); await open(detail.id)
            })}>Delete content</button></details>
        </>}
      </section>}
    </>}
    {tab === 'Website sources' && <section className="panel knowledge-panel"><h2>Official website</h2>
      <p>Scan the public Yoshitha Infra site. Imported pages remain drafts until reviewed.</p>
      <div className="knowledge-actions">{[true, false].map(dry => <button key={String(dry)} className={dry ? 'secondary' : 'primary'} disabled={busy}
        onClick={() => void act(async () => { setScan(await post<Scan>(root + `/website/run?dry_run=${dry}&limit=45`)); await refresh() })}>{dry ? 'Preview website scan' : 'Import website drafts'}</button>)}</div>
      {scan && <section><h3>Scan inventory</h3><p>{scan.documents.length} documents · {scan.created} draft versions created · {scan.chunks} chunks indexed · Robots HTTP {scan.robots_status} · {scan.sitemaps} sitemaps</p>
        {scan.projects.length > 0 && <p>Project candidates · {scan.projects.join(', ')}</p>}
        <ul>{scan.documents.map(item => <li key={item.url}><CitationLink citation={{ url: item.url, title: item.title, document_id: '', version: 1, verified_at: null }} /> · {label(item.processing)}</li>)}</ul>
        {scan.failures.length > 0 && <details><summary>Skipped or failed sources ({scan.failures.length})</summary><ul>{scan.failures.map((item, i) => <li key={i}>{item.url} · {item.reason}</li>)}</ul></details>}
      </section>}
      <div className="knowledge-table"><table><thead><tr><th>Source</th><th>Type</th><th>Seen</th><th>Manage</th></tr></thead>
        <tbody>{sources.map(source => <tr key={source.id}><td>{source.label}</td><td>{source.kind}</td><td>{stamp(source.last_seen_at)}</td>
          <td><button className="secondary" disabled={busy} onClick={() => void act(async () => {
            await post(root + '/sources/' + source.id, { active: !source.active }); await refresh()
          })}>{source.active ? 'Disable source' : 'Activate source'}</button></td></tr>)}</tbody></table></div>
      {!sources.length && <p>No imported sources yet.</p>}
    </section>}
    {tab === 'Projects' && <section className="panel knowledge-panel"><h2>Project knowledge</h2>
      <div className="knowledge-actions"><button className="secondary" onClick={() => { setProject(undefined); setEditingProject(true) }}>Add verified project</button>
        {projects.map(item => <button key={item.id} className="secondary" onClick={() => { setProject(item); setEditingProject(true) }}>{item.name}</button>)}</div>
      {editingProject && <form className="knowledge-form" key={project?.id ?? 'new'} onSubmit={event => {
        event.preventDefault(); const data = new FormData(event.currentTarget)
        void act(async () => {
          await post(root + '/projects', {
            id: project?.id, name: formValue(data, 'name'), region: formValue(data, 'region'), category: formValue(data, 'category'),
            aliases: formValue(data, 'aliases').split(',').map(value => value.trim()).filter(Boolean), document_id: formValue(data, 'document'),
          }); await refresh(); setEditingProject(false)
        })
      }}>
        <label>Project name <input name="name" defaultValue={project?.name} maxLength={150} required /></label>
        <label>Region <input name="region" defaultValue={project?.region} maxLength={100} required /></label>
        <label>Property category <input name="category" defaultValue={project?.metadata.category} maxLength={120} /></label>
        <label>Aliases, separated by commas <input name="aliases" defaultValue={project?.aliases.join(', ')} /></label>
        <label>Approved source document <select name="document" defaultValue={project?.document_id ?? ''} required>
          <option value="">Select approved evidence</option>{approvedDocs.filter(doc => !doc.project_id || doc.project_id === project?.id).map(doc => <option key={doc.id} value={doc.id}>{doc.title} · v{doc.version}</option>)}</select></label>
        <button className="primary" disabled={busy}>Save verified project</button></form>}
    </section>}
    {tab === 'Verified facts' && <section className="panel knowledge-panel"><h2>Verified facts</h2>
      <p>Current commercial claims require an approved record and an active validity period.</p>
      <form className="knowledge-form" onSubmit={event => {
        event.preventDefault(); const form = event.currentTarget; const data = new FormData(form)
        void act(async () => {
          await post(root + '/facts', { project_id: formValue(data, 'project'), document_id: formValue(data, 'document'),
            kind: formValue(data, 'kind'), value: formValue(data, 'value'), valid_from: toIso(formValue(data, 'from')), valid_until: toIso(formValue(data, 'until')) })
          form.reset(); await refresh(); setNotice('Fact saved as a draft.')
        })
      }}>
        <label>Project <ProjectSelect projects={projects} required /></label>
        <label>Approved evidence <select name="document" required><option value="">Select approved evidence</option>
          {approvedDocs.filter(doc => doc.project_id).map(doc => <option key={doc.id} value={doc.id}>{doc.title} · v{doc.version}</option>)}</select></label>
        <label>Fact type <select name="kind">{kinds.map(kind => <option key={kind} value={kind}>{label(kind)}</option>)}</select></label>
        <label>Exact value in evidence <input name="value" maxLength={300} required /></label>
        <label>Valid from <input name="from" type="datetime-local" required /></label><label>Valid until <input name="until" type="datetime-local" required /></label>
        <button className="primary" disabled={busy}>Save draft fact</button>
      </form>
      <div className="knowledge-table"><table><thead><tr><th>Project &amp; fact</th><th>Review</th><th>Valid until</th><th>Actions</th></tr></thead>
        <tbody>{facts.map(fact => <tr key={fact.id}><td>{projects.find(item => item.id === fact.project_id)?.name} · {label(fact.kind)}<br />{fact.value}</td><td>{label(fact.status)}</td>
          <td>{stamp(fact.valid_until)}</td><td><div className="knowledge-actions">{transitions[fact.status]?.map(status => <button key={status} className="secondary" disabled={busy}
            onClick={() => void act(async () => { await post(root + `/facts/${fact.id}/review`, { status }); await refresh() })}>{label(status)}</button>)}</div></td></tr>)}</tbody></table></div>
      {!facts.length && <p>No property facts have been recorded.</p>}
    </section>}
  </>
}

export function RetrievalPlayground({ onExpired }: { onExpired: () => void }) {
  const [projects, setProjects] = useState<Project[]>([])
  const [result, setResult] = useState<SearchResult>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [follow, setFollow] = useState(false)
  useEffect(() => {
    void request<Project[]>(root + '/projects').then(setProjects, failure => {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    })
  }, [onExpired])
  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('')
    const data = new FormData(event.currentTarget)
    try {
      setResult(await post<SearchResult>(root + '/search', {
        query: formValue(data, 'query'), language: formValue(data, 'language'), method: formValue(data, 'method'),
        preview: formValue(data, 'mode') === 'preview', project_id: formValue(data, 'project') || null,
        context_id: follow ? result?.context_project_id : null,
      }))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(errorMessage(failure))
    } finally { setBusy(false) }
  }
  return <>
    <div className="page-heading"><div><h1>Retrieval Playground</h1><p>Test how local retrieval selects source evidence and responds to customer enquiries.</p></div>
      <a className="secondary knowledge-link" href="#knowledge">Knowledge Base</a></div>
    <section className="panel knowledge-panel"><form className="knowledge-form knowledge-editor" onSubmit={search}>
      <label>Customer query <textarea name="query" rows={3} maxLength={800} required placeholder="Ask about a project, location or amenity" /></label>
      <label>Response language <select name="language" defaultValue="en-IN">{Object.entries(languageNames).map(([code, name]) => <option key={code} value={code as Language}>{name}</option>)}</select></label>
      <label>Project filter <ProjectSelect projects={projects} /></label>
      <label>Evidence scope <select name="mode"><option value="approved">Approved customer knowledge</option><option value="preview">Administrator preview, including drafts</option></select></label>
      <label>Ranking method <select name="method"><option value="hybrid">Hybrid</option><option value="lexical">Lexical</option><option value="semantic">Semantic</option></select></label>
      {result?.context_project_id && <label className="knowledge-checkbox"><input type="checkbox" checked={follow} onChange={e => setFollow(e.target.checked)} /> Use the previous project for follow-up</label>}
      <button className="primary" disabled={busy}>{busy ? 'Searching…' : 'Run retrieval'}</button>
    </form>{error && <p className="error" role="alert">{error}</p>}</section>
    {result && <div className="knowledge-results">
      <section className="panel knowledge-panel"><h2>{result.mode === 'preview' ? 'Administrator preview' : 'Grounded answer'}</h2>
        {result.mode === 'preview' && <p role="status">Preview includes unapproved content and is unavailable to customers.</p>}
        <p className="knowledge-answer">{result.answer}</p>
        <p>{label(result.outcome)} · {result.latency_ms} ms · {result.topic ? label(result.topic) : 'No supported topic'}{!result.semantic_available && ' · Local embeddings unavailable'}</p>
        {result.projects.length > 0 && <><h3>Matched projects</h3>{result.projects.map(project => <p key={project.id}>{project.name} · {project.region}{project.metadata.category && ` · ${project.metadata.category}`}</p>)}</>}
        {result.citations.length > 0 && <><h3>Citations</h3><ul>{result.citations.map((citation, i) => <li key={i}><CitationLink citation={citation} /> · v{citation.version}
          {citation.heading && ` · ${citation.heading}`}{citation.valid_until && ` · Valid until ${stamp(citation.valid_until)}`}</li>)}</ul></>}
      </section>
      <section className="panel knowledge-panel"><h2>Retrieved evidence</h2>
        {!result.hits.length && <p>No descriptive chunks matched this query.</p>}
        {result.hits.map(hit => <article className="knowledge-hit" key={hit.chunk_id}><h3>{hit.heading}</h3>
          <p><CitationLink citation={hit} /> · v{hit.version} · {label(hit.status)}</p><p>{hit.excerpt}</p>
          <p className="knowledge-hint">Lexical {hit.lexical_score?.toFixed(3) ?? '—'} · Semantic {hit.semantic_score?.toFixed(3) ?? '—'} · Fusion {hit.fusion_score.toFixed(4)}</p></article>)}
      </section>
    </div>}
  </>
}
