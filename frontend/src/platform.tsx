import '@xyflow/react/dist/style.css'
import './builder/styles.css'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ReactFlowProvider } from '@xyflow/react'
import { BookOpen, KeyRound, LibraryBig, Plug, Search, Users } from 'lucide-react'
import { useId, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import type { Role, Workspace } from './api'
import { Alert, formatDateTime, Modal } from './components'
import { builderApi } from './builder/api'
import { GraphCanvas } from './builder/canvas'
import type { Schema } from './builder/model'
import type { JsonObject } from './execution-api'
import { platformApi } from './platform-api'
import type { Connection, Integration, Template } from './platform-api'
import { canAdminister, canEdit, useWorkspace } from './shell'
import { identityKey, workspaceKey } from './state'

function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error>()
  async function run(task: () => Promise<unknown>) {
    setError(undefined); setBusy(true)
    try { await task() } catch (issue) { setError(issue instanceof Error ? issue : new Error('The request failed.')) }
    finally { setBusy(false) }
  }
  return { busy, error, run }
}

function Notice({ text, title, close }: { text: string; title: string; close: () => void }) {
  const [copied, setCopied] = useState(false)
  return <Modal title={title} onClose={close}><div className="forge-dialog">
    <p>Copy this value before closing this dialog.</p>
    <textarea readOnly className="json-block" aria-label={title} value={text} />
    {navigator.clipboard && <button className="button secondary" onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true)).catch(() => setCopied(false))}>
      {copied ? 'Copied' : 'Copy value'}</button>}
  </div></Modal>
}

const label = (field: string) => field.replaceAll('_', ' ').replace(/^./, (char) => char.toUpperCase())
const knownRoles: Exclude<Role, 'owner'>[] = ['viewer', 'operator', 'editor', 'admin']

function Field({ name, supplied, required, value, set }: { name: string; supplied: Schema; required: boolean; value: string; set: (next: string) => void }) {
  const schema = supplied.anyOf?.find((item) => item.type !== 'null') ?? supplied
  const secret = schema.format === 'password' || ['token', 'url', 'password', 'client_secret', 'refresh_token'].includes(name)
  return <label className="forge-field"><span>{label(name)}{required ? ' *' : ''}</span>
    {schema.type === 'boolean' ? <select value={value} onChange={(event) => set(event.target.value)}>
      <option value="">Default</option><option value="true">Enabled</option><option value="false">Disabled</option>
    </select> : schema.type === 'array' ? <textarea required={required} rows={2} value={value} placeholder="One item per line" onChange={(event) => set(event.target.value)} /> :
      <input autoComplete={secret ? 'new-password' : 'off'} spellCheck={false} type={secret ? 'password' : schema.type === 'integer' ? 'number' : 'text'}
        required={required} value={value} placeholder={schema.default === undefined ? undefined : String(schema.default)} onChange={(event) => set(event.target.value)} />}
  </label>
}

function ConnectionForm({ workspace, integration, connection, close, saved }: {
  workspace: Workspace; integration: Integration; connection?: Connection; close: () => void; saved: () => Promise<void>
}) {
  const [alias, setAlias] = useState(connection?.alias ?? '')
  const [values, setValues] = useState<Record<string, string>>({})
  const action = useAction()
  const fields = Object.entries(integration.schema.properties ?? {})
  return <Modal title={connection ? 'Replace connection settings' : `Configure ${integration.label}`} onClose={close}>
    <form className="forge-dialog" onSubmit={(event) => {
      event.preventDefault()
      void action.run(async () => {
        const configuration: JsonObject = {}
        for (const [name, raw] of fields) {
          const value = values[name]
          if (!value?.trim()) continue
          const field = raw.anyOf?.find((item) => item.type !== 'null') ?? raw
          configuration[name] = field.type === 'boolean' ? value === 'true'
            : field.type === 'integer' ? Number(value)
            : field.type === 'array' ? value.split('\n').map((line) => line.trim()).filter(Boolean) : value
        }
        if (connection) await platformApi.rotate(workspace.id, connection.alias, connection.revision, configuration)
        else await platformApi.createConnection(workspace.id, alias, integration.kind, configuration)
        await saved(); close()
      })
    }}>
      <p>{integration.setup}</p>
      {connection && <p>Enter the complete replacement configuration. Stored values stay hidden.</p>}
      {action.error && <Alert error={action.error} />}
      <label className="forge-field"><span>Credential alias</span><input value={alias} disabled={Boolean(connection)} required pattern="[A-Za-z][A-Za-z0-9_-]{0,63}" onChange={(event) => setAlias(event.target.value)} /></label>
      {fields.map(([name, schema]) => <Field key={name} name={name} supplied={schema}
        required={integration.schema.required?.includes(name) ?? false} value={values[name] ?? ''}
        set={(value) => setValues((previous) => ({ ...previous, [name]: value }))} />)}
      <button className="button primary" disabled={action.busy}>{action.busy ? 'Saving…' : 'Save encrypted connection'}</button>
    </form>
  </Modal>
}

function Integrations({ workspace }: { workspace: Workspace }) {
  const cache = useQueryClient()
  const key = [...workspaceKey(workspace.id), 'connections']
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => platformApi.connections(workspace.id, signal) })
  const action = useAction()
  const [filter, setFilter] = useState('')
  const [editing, setEditing] = useState<{ integration: Integration; connection?: Connection }>()
  const [notice, setNotice] = useState('')
  const [revoke, setRevoke] = useState<Connection>()
  const admin = canAdminister(workspace)
  const refresh = () => cache.invalidateQueries({ queryKey: key })
  const catalog = query.data?.catalog.filter((item) => item.label.toLowerCase().includes(filter.trim().toLowerCase()))
  return <>
    <header className="page-header"><div><h1>Integration Centre</h1><p>Connect services with workspace credentials and check their status.</p></div><Plug size={25} /></header>
    {(query.error ?? action.error) && <Alert error={(query.error ?? action.error)!} />}
    {query.isPending && <p role="status">Loading integrations…</p>}
    {query.data && !query.data.vault_available && <p className="panel platform-empty">The vault needs an operator-managed encryption key before it can accept credentials.</p>}
    {notice && <p className="panel platform-empty" role="status">{notice}</p>}
    <label className="platform-search"><Search size={16} /><input aria-label="Search integrations" placeholder="Search integrations" value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
    <div className="platform-grid">{catalog?.map((item) => {
      const rows = query.data!.connections.filter((row) => row.kind === item.kind)
      return <article className="panel studio-panel" key={item.kind}>
        <div className="platform-card-head"><h2>{item.label}</h2><span>{rows.some((row) => row.configured) ? 'Configured' : 'Needs setup'}</span></div>
        <p className="muted">{item.setup}</p>
        {item.optional_project && <p className="muted">Optional portfolio adapter. Test against your deployment.</p>}
        {rows.map((row) => <div className="platform-connection" key={row.id}>
          <strong>{row.alias}</strong><small>{!row.configured ? 'Revoked' : row.check_status?.replaceAll('_', ' ') ?? 'Untested'} · Revision {row.revision}</small>
          {admin && <div className="forge-actions">
            <button className="button secondary small" disabled={action.busy || !row.configured} onClick={() => void action.run(async () => {
              setNotice(''); const result = await platformApi.testConnection(workspace.id, row.alias); await refresh()
              setNotice(result.error?.message ?? (result.check_status === 'configuration_valid' ? 'Configuration checked. This connector has no passive test endpoint.' : 'Connection verified.'))
            })}>Test</button>
            <button className="button secondary small" onClick={() => setEditing({ integration: item, connection: row })}>Rotate</button>
            <button className="button secondary small" disabled={!row.configured || action.busy} onClick={() => void action.run(async () => {
              await platformApi.rotate(workspace.id, row.alias, row.revision); await refresh()
            })}>Re-encrypt</button>
            <button className="button danger-outline small" disabled={!row.configured || action.busy} onClick={() => setRevoke(row)}>Revoke</button>
          </div>}
        </div>)}
        {admin && <button className="button secondary" disabled={!query.data?.vault_available} onClick={() => setEditing({ integration: item })}>Configure</button>}
      </article>
    })}</div>
    {catalog?.length === 0 && <p className="panel platform-empty">No integrations match this search.</p>}
    {editing && <ConnectionForm {...editing} workspace={workspace} close={() => setEditing(undefined)} saved={refresh} />}
    {revoke && <Modal title="Revoke connection?" onClose={() => setRevoke(undefined)}><div className="forge-dialog">
      <p>Runs using {revoke.alias} will need replacement credentials.</p>
      <button className="button danger" disabled={action.busy} onClick={() => void action.run(async () => {
        await platformApi.revokeConnection(workspace.id, revoke.alias); await refresh(); setRevoke(undefined)
      })}>Revoke connection</button>
    </div></Modal>}
  </>
}

function Templates({ workspace }: { workspace: Workspace }) {
  const [term, setTerm] = useState('')
  const [category, setCategory] = useState('')
  const [selected, setSelected] = useState<Template>()
  const [nodes, setNodes] = useState<string[]>([])
  const [edge, setEdge] = useState<number | null>(null)
  const action = useAction()
  const navigate = useNavigate()
  const cache = useQueryClient()
  const query = useQuery({ queryKey: [...workspaceKey(workspace.id), 'templates', term, category],
    queryFn: ({ signal }) => platformApi.templates(workspace.id, term, category, signal) })
  const library = useQuery({ queryKey: ['forge-library'], queryFn: ({ signal }) => builderApi.nodes(signal), enabled: Boolean(selected) })
  return <>
    <header className="page-header"><div><h1>Template marketplace</h1><p>Preview and import a curated workflow into this workspace.</p></div><LibraryBig size={25} /></header>
    <div className="dashboard-filter">
      <label className="platform-search"><Search size={16} /><input aria-label="Search templates" placeholder="Search templates" value={term} onChange={(event) => setTerm(event.target.value)} /></label>
      <label>Category <select value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>
        {['AI', 'Data', 'Documents', 'Operations', 'Reporting'].map((item) => <option key={item}>{item}</option>)}</select></label>
    </div>
    {query.error && <Alert error={query.error} />}
    {query.isPending && <p role="status">Loading templates…</p>}
    {query.data?.length === 0 && <p className="panel platform-empty">No templates match these filters.</p>}
    <div className="platform-grid">{query.data?.map((item) => <article className="panel studio-panel" key={item.slug}>
      <div className="platform-card-head"><h2>{item.name}</h2><span>{item.category}</span></div>
      <p className="muted">{item.description}</p>
      <small>{item.credentials.length ? item.credentials.join(' · ') : 'No credentials required'}</small>
      <button className="button secondary" onClick={() => { setSelected(item); setNodes([]); setEdge(null) }}>Preview template<span className="sr-only"> {item.name}</span></button>
    </article>)}</div>
    {selected && <Modal title={selected.name} onClose={() => setSelected(undefined)}><div className="forge-dialog">
      {action.error && <Alert error={action.error} />}
      <p>{selected.setup}</p>
      <p>{selected.credentials.length ? selected.credentials.join(' · ') : 'No credentials required'}</p>
      {library.data && <section className="studio-preview" aria-label="Template workflow">
        <ReactFlowProvider><GraphCanvas graph={selected.graph} library={new Map(library.data.map((item) => [item.type, item]))}
          issues={[]} selected={nodes} selectedEdge={edge} writable={false} statuses={new Map()} onSelect={setNodes}
          onEdge={setEdge} onConnect={() => {}} onMove={() => {}} onDropNode={() => {}} /></ReactFlowProvider></section>}
      <details><summary>Example inputs</summary><pre>{JSON.stringify(selected.sample, null, 2)}</pre></details>
      <button className="button primary" disabled={!canEdit(workspace) || action.busy} onClick={() => void action.run(async () => {
        const draft = await platformApi.importTemplate(workspace.id, selected.slug)
        await cache.invalidateQueries({ queryKey: workspaceKey(workspace.id) }); navigate(`/workflows/${draft.id}/builder`)
      })}>Import as draft</button>
    </div></Modal>}
  </>
}

function RoleInput({ label: name, value, set, owner, disabled }: {
  label: string; value: string; set: (value: Exclude<Role, 'owner'>) => void; owner: boolean; disabled?: boolean
}) {
  return <label className="forge-field"><span>{name}</span><select value={value} disabled={disabled} onChange={(event) => set(event.target.value as Exclude<Role, 'owner'>)}>
    {value === 'owner' && <option value="owner">Owner</option>}
    {knownRoles.filter((role) => role !== 'admin' || owner || value === 'admin').map((role) => <option value={role} key={role}>{label(role)}</option>)}
  </select></label>
}

function Team({ workspace }: { workspace: Workspace }) {
  const cache = useQueryClient()
  const action = useAction()
  const [team, setTeam] = useState('')
  const [code, setCode] = useState('')
  const [issued, setIssued] = useState('')
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Exclude<Role, 'owner'>>('viewer')
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  const [remove, setRemove] = useState<{ id: string; label: string }>()
  const prefix = workspaceKey(workspace.id)
  const admin = canAdminister(workspace)
  const teamAdmin = admin && workspace.kind === 'team'
  const members = useQuery({ queryKey: [...prefix, 'members'], queryFn: ({ signal }) => platformApi.members(workspace.id, signal) })
  const invitations = useQuery({ queryKey: [...prefix, 'invitations'], enabled: teamAdmin, queryFn: ({ signal }) => platformApi.invitations(workspace.id, signal) })
  const sessions = useQuery({ queryKey: [...prefix, 'sessions'], queryFn: ({ signal }) => platformApi.sessions(signal) })
  const audit = useQuery({ queryKey: [...prefix, 'audit', offset], enabled: admin, queryFn: ({ signal }) => platformApi.audit(workspace.id, offset, signal) })
  const error = action.error ?? members.error ?? sessions.error ?? invitations.error ?? audit.error
  const refresh = () => cache.invalidateQueries({ queryKey: prefix })
  return <>
    <header className="page-header"><div><h1>Workspaces</h1><p>{workspace.name} · {label(workspace.kind)} · {label(workspace.role)}</p></div><Users size={25} /></header>
    {error && <Alert error={error} />}
    {status && <p className="panel platform-empty" role="status">{status}</p>}
    <div className="studio-grid">
      <div className="studio-stack">
        <section className="panel studio-panel"><h2>Members</h2>
          {members.isPending && <p role="status">Loading members…</p>}
          {members.data?.map((member) => <div className="forge-list-item platform-wrap" key={member.id}>
            <span><strong>{member.display_name}</strong><small className="platform-block">{member.email}</small></span>
            {teamAdmin && member.role !== 'owner' && (workspace.role === 'owner' || member.role !== 'admin') ? <>
              <RoleInput label={`Role for ${member.display_name}`} value={member.role} owner={workspace.role === 'owner'} disabled={action.busy}
                set={(value) => void action.run(async () => { await platformApi.changeMember(workspace.id, member.id, value); await refresh() })} />
              <button className="button danger-outline small" onClick={() => setRemove({ id: member.id, label: member.display_name })}>Remove member</button>
            </> : <span>{label(member.role)}</span>}
          </div>)}
        </section>
        {teamAdmin && <section className="panel studio-panel"><h2>Invitations</h2>
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            void action.run(async () => { const invite = await platformApi.invite(workspace.id, email, role); setIssued(invite.code ?? ''); setEmail(''); await refresh() })
          }}>
            <label className="forge-field"><span>Invite email</span><input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            <RoleInput label="Invitation role" value={role} owner={workspace.role === 'owner'} set={setRole} />
            <button className="button primary" disabled={action.busy}>Create invitation</button>
          </form>
          {invitations.data?.map((item) => <div className="forge-list-item platform-wrap" key={item.id}>
            <span>{item.email} · {item.role}</span><small>{item.accepted_at ? 'Accepted' : item.revoked_at ? 'Revoked' : `Expires ${formatDateTime(item.expires_at)}`}</small>
            {!item.accepted_at && !item.revoked_at && (item.role !== 'admin' || workspace.role === 'owner') &&
              <button className="button secondary small" disabled={action.busy} onClick={() => void action.run(async () => {
                await platformApi.revokeInvite(workspace.id, item.id); await refresh()
              })}>Revoke invitation</button>}
          </div>)}
        </section>}
        {admin && <section className="panel studio-panel"><h2>Workspace audit</h2>
          {audit.data?.length === 0 && <p className="muted">No audit events.</p>}
          {audit.data?.map((entry) => <div className="forge-list-item platform-wrap" key={entry.id}>
            <strong>{entry.action} · {entry.resource_name}</strong><small>{entry.actor ?? 'System'} · {formatDateTime(entry.created_at)}</small>
          </div>)}
          <Pages offset={offset} set={setOffset} more={audit.data?.length === 50} />
        </section>}
      </div>
      <div className="studio-stack">
        <section className="panel studio-panel"><h2>Create a team workspace</h2>
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            void action.run(async () => { const item = await platformApi.createTeam(team); setTeam(''); setStatus(`${item.name} is available in the workspace switcher.`); await cache.invalidateQueries({ queryKey: identityKey }) })
          }}>
            <label className="forge-field"><span>Team name</span><input required maxLength={100} value={team} onChange={(event) => setTeam(event.target.value)} /></label>
            <button className="button primary" disabled={action.busy}>Create team</button>
          </form>
        </section>
        <section className="panel studio-panel"><h2>Accept an invitation</h2>
          <p className="muted">Use the account with the invited email address.</p>
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            void action.run(async () => { const item = await platformApi.accept(code.trim()); setCode(''); setStatus(`${item.name} is available in the workspace switcher.`); await cache.invalidateQueries({ queryKey: identityKey }) })
          }}>
            <label className="forge-field"><span>Invitation code</span><input type="password" autoComplete="off" required value={code} onChange={(event) => setCode(event.target.value)} /></label>
            <button className="button secondary" disabled={action.busy}>Accept invitation</button>
          </form>
        </section>
        <section className="panel studio-panel"><h2>Sign-in sessions</h2>
          {sessions.data?.map((item) => <div className="forge-list-item platform-wrap" key={item.id}>
            <span>{item.current ? 'Current session' : formatDateTime(item.created_at)}</span>
            <button className="button secondary small" disabled={item.current || action.busy} onClick={() => void action.run(async () => { await platformApi.revokeSession(item.id); await refresh() })}>Revoke session</button>
          </div>)}
        </section>
      </div>
    </div>
    {issued && <Notice title="Invitation code" text={issued} close={() => setIssued('')} />}
    {remove && <Modal title={`Remove ${remove.label}?`} onClose={() => setRemove(undefined)}><div className="forge-dialog">
      <p>This also revokes API keys issued by that member for this workspace.</p>
      <button className="button danger" disabled={action.busy} onClick={() => void action.run(async () => {
        await platformApi.removeMember(workspace.id, remove.id); await refresh(); setRemove(undefined)
      })}>Remove workspace member</button>
    </div></Modal>}
  </>
}

function Pages({ offset, set, more }: { offset: number; set: (offset: number) => void; more: boolean }) {
  return <div className="forge-actions">
    {offset > 0 && <button className="button secondary small" onClick={() => set(offset - 50)}>Newer</button>}
    {more && <button className="button secondary small" onClick={() => set(offset + 50)}>Older</button>}
  </div>
}

function Developer({ workspace }: { workspace: Workspace }) {
  const cache = useQueryClient()
  const action = useAction()
  const [name, setName] = useState('')
  const [scopes, setScopes] = useState<string[]>([])
  const [days, setDays] = useState(30)
  const [secret, setSecret] = useState('')
  const [offset, setOffset] = useState(0)
  const [revoke, setRevoke] = useState<string>()
  const id = useId()
  const prefix = workspaceKey(workspace.id)
  const admin = canAdminister(workspace)
  const keys = useQuery({ queryKey: [...prefix, 'keys'], enabled: admin, queryFn: ({ signal }) => platformApi.keys(workspace.id, signal) })
  const usage = useQuery({ queryKey: [...prefix, 'usage', offset], enabled: admin, queryFn: ({ signal }) => platformApi.usage(workspace.id, offset, signal) })
  const error = action.error ?? keys.error ?? usage.error
  const refresh = () => cache.invalidateQueries({ queryKey: prefix })
  return <>
    <header className="page-header"><div><h1>Developer Centre</h1><p>Use the REST API, scoped keys, and webhook delivery contracts.</p></div><BookOpen size={25} /></header>
    {error && <Alert error={error} />}
    <div className="studio-grid">
      <div className="studio-stack">
        <section className="panel studio-panel"><h2>API reference</h2>
          <div className="forge-actions"><a className="button secondary" href="/api/docs" target="_blank" rel="noreferrer">Swagger UI</a>
            <a className="button secondary" href="/api/openapi.json" target="_blank" rel="noreferrer">OpenAPI JSON</a></div>
          <p className="muted">Send a bearer API key and add X-FlowForge-Request: 1 on mutations. Keys can only act in their issuing workspace and on their selected scopes.</p>
          <pre className="json-block">{`GET /api/v1/workspaces/${workspace.id}/workflows\nAuthorization: Bearer <API_KEY>`}</pre>
        </section>
        <section className="panel studio-panel"><h2>Webhooks</h2><p className="muted">Deploy a trigger from a published workflow. Send the configured HTTP method, its bearer token or GitHub signature, and a stable delivery ID.</p>
          <pre className="json-block">{'POST /api/v1/webhooks/{trigger_id}\nAuthorization: Bearer <WEBHOOK_TOKEN>\nIdempotency-Key: <event-id>\n\n202 Accepted · execution ID and status'}</pre>
        </section>
        {admin && <section className="panel studio-panel"><h2>API usage history</h2>
          {usage.isPending && <p role="status">Loading usage…</p>}
          {usage.data?.length === 0 && <p className="muted">No key-authenticated requests have been recorded.</p>}
          {usage.data?.map((entry) => <div className="forge-list-item platform-wrap" key={entry.id}>
            <strong>{entry.method} {entry.route}</strong><small>{entry.status} · {entry.key_name} · {entry.duration_ms} ms · {formatDateTime(entry.created_at)}</small>
          </div>)}
          <Pages offset={offset} set={setOffset} more={usage.data?.length === 50} />
        </section>}
      </div>
      <section className="panel studio-panel"><h2><KeyRound size={17} className="platform-inline" /> API keys</h2>
        {!admin && <p className="muted">An owner or admin can manage API keys.</p>}
        {admin && <>
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            void action.run(async () => { const result = await platformApi.createKey(workspace.id, name, scopes, days); setSecret(result.secret ?? ''); setName(''); setScopes([]); await refresh() })
          }}>
            <label className="forge-field"><span>Key name</span><input required value={name} maxLength={100} onChange={(event) => setName(event.target.value)} /></label>
            <label className="forge-field"><span>Expires after days</span><input required type="number" min={1} max={365} value={days} onChange={(event) => setDays(Number(event.target.value))} /></label>
            <fieldset className="studio-tools"><legend>Permission scopes</legend>{keys.data?.scopes.map((scope) => <label key={scope} htmlFor={`${id}-${scope}`}>
              <input id={`${id}-${scope}`} type="checkbox" checked={scopes.includes(scope)} onChange={(event) => setScopes(event.target.checked ? [...scopes, scope] : scopes.filter((item) => item !== scope))} />
              {scope}</label>)}</fieldset>
            <button className="button primary" disabled={action.busy || !scopes.length}>Create API key</button>
          </form>
          {keys.data?.keys.map((item) => <div className="forge-list-item platform-wrap" key={item.id}>
            <span><strong>{item.name}</strong><small className="platform-block">{item.prefix} · {item.scopes.join(', ')}</small></span>
            {!item.revoked_at ? <button className="button secondary small" onClick={() => setRevoke(item.id)}>Revoke key</button> : <small>Revoked</small>}
          </div>)}
        </>}
      </section>
    </div>
    {secret && <Notice title="New API key" text={secret} close={() => setSecret('')} />}
    {revoke && <Modal title="Revoke API key?" onClose={() => setRevoke(undefined)}><div className="forge-dialog">
      <button className="button danger" disabled={action.busy} onClick={() => void action.run(async () => {
        await platformApi.revokeKey(workspace.id, revoke); await refresh(); setRevoke(undefined)
      })}>Revoke API key</button>
    </div></Modal>}
  </>
}

const views = { integrations: Integrations, templates: Templates, team: Team, developer: Developer }
export default function Platform({ page }: { page: keyof typeof views }) {
  const workspace = useWorkspace()
  const View = views[page]
  return <section key={`${workspace.id}/${page}`} className="platform-page"><View workspace={workspace} /></section>
}
