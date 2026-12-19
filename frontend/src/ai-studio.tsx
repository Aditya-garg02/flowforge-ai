import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, Check, GitBranch, Sparkles } from 'lucide-react'
import { ReactFlowProvider } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { request, write } from './api'
import type { Workflow } from './api'
import { Alert, formatDateTime, Modal } from './components'
import type { JsonObject } from './execution-api'
import { canEdit, useWorkspace } from './shell'
import { workspaceKey } from './state'
import { jsonObject } from './builder/dialogs'
import { parseGraph } from './builder/model'
import { GraphCanvas } from './builder/canvas'
import { builderApi } from './builder/api'
import './builder/styles.css'

type Selection = { provider: string; model: string }
type Usage = { requests: number; provider: string; model: string; input_tokens: number | null;
  output_tokens: number | null; estimated_cost: number | null; measured_requests: number }
type ProviderList = { configuration_error: boolean; providers: {
  id: string; kind: string; available: boolean; models: { name: string; input_price: number | null; output_price: number | null }[]
}[]; tools: Record<string, { description: string; requires_approval: boolean }> }
type RecordView = { id: string; kind: string; provider: string; model: string; status: string; created_at: string; request: JsonObject;
  result: JsonObject | null; error: { code: string; message: string } | null;
  input_tokens: number | null; output_tokens: number | null; estimated_cost: number | null;
  logs: { name?: string; event: string }[];
  pending: { function: { name: string; arguments: string } } | null }
type AgentSpec = Selection & {
  name: string; description: string; instructions: string; temperature: number; max_output: number; token_budget: number;
  timeout: number; max_tool_calls: number; tools: string[]; approval_all_tools: boolean; output_schema: JsonObject | null
}
type Agent = { id: string; version_id: string; version: number; spec: AgentSpec; created_at: string }
type Finding = { code: string; nodes: string[]; message: string }
type Optimization = { issues: Finding[]; findings: Finding[] }
const route = (workspace: string, path: string) => `/workspaces/${workspace}${path}`
const dollars = (value: number | null) => value === null ? 'Unavailable' : new Intl.NumberFormat('en', { style: 'currency', currency: 'USD', maximumFractionDigits: 6 }).format(value)
const initialAgent: Omit<AgentSpec, keyof Selection> = {
  name: '', description: '', instructions: '', temperature: 0.2, max_output: 800, token_budget: 12000,
  timeout: 45, max_tool_calls: 2, tools: [], approval_all_tools: false, output_schema: null,
}

function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error>()
  async function act(operation: () => Promise<unknown>) {
    setBusy(true); setError(undefined)
    try { await operation() } catch (error) { setError(error instanceof Error ? error : new Error('The request could not be completed.')) }
    finally { setBusy(false) }
  }
  return { busy, error, act }
}

function useProviders(workspace: string) {
  return useQuery({ queryKey: [...workspaceKey(workspace), 'ai-providers'],
    queryFn: ({ signal }) => request<ProviderList>(route(workspace, '/ai/providers'), { signal }) })
}

function ModelPicker({ data, value, set, disabled }: {
  data?: ProviderList; value?: Selection; set: (value?: Selection) => void; disabled?: boolean
}) {
  const usable = data?.providers.flatMap((provider) => provider.available ? provider.models.map((model) => ({
    provider: provider.id, model: model.name,
  })) : []) ?? []
  const selected = usable.findIndex((item) => item.provider === value?.provider && item.model === value?.model)
  return <label className="forge-field"><span>Provider and model</span><select disabled={disabled || !usable.length} value={selected < 0 ? '' : String(selected)}
    onChange={(event) => set(event.target.value ? usable[Number(event.target.value)] : undefined)}>
    <option value="">{usable.length ? 'Choose a model' : 'No available provider'}</option>
    {usable.map((item, i) => <option key={`${item.provider}/${item.model}`} value={i}>{item.provider} · {item.model}</option>)}
  </select></label>
}

function Outcome({ entry }: { entry: RecordView }) {
  return <div className="studio-result">
    <div className="studio-meta"><strong>{entry.status.replaceAll('_', ' ')}</strong><span>{entry.provider} · {entry.model}</span>
      <small>{entry.input_tokens ?? '—'} input tokens · {entry.output_tokens ?? '—'} output tokens · {dollars(entry.estimated_cost)}</small></div>
    {entry.error && <Alert error={new Error(entry.error.message)} />}
    {entry.logs.length > 0 && <details><summary>Agent logs</summary><ul>{entry.logs.map((log, index) => <li key={index}>{log.event}{log.name && ` · ${log.name}`}</li>)}</ul></details>}
  </div>
}

function ProviderSettings({ workspace, writable }: { workspace: string; writable: boolean }) {
  const providers = useProviders(workspace)
  const [selection, setSelection] = useState<Selection>()
  const [health, setHealth] = useState<{ status: string; error: { message: string } | null }>()
  const action = useAction()
  const usage = useQuery({ queryKey: [...workspaceKey(workspace), 'ai-usage'],
    queryFn: ({ signal }) => request<Usage[]>(route(workspace, '/ai/usage'), { signal }) })
  return <section className="panel studio-panel"><h2>Providers and usage</h2>
    {providers.isPending && <p role="status">Loading providers…</p>}
    {(providers.error ?? action.error ?? usage.error) && <Alert error={(providers.error ?? action.error ?? usage.error)!} />}
    {providers.data?.configuration_error && <p role="alert">The deployment’s provider configuration is invalid.</p>}
    {providers.data?.providers.length === 0 && <p className="muted">No AI provider is configured. Workflow execution and deterministic optimization are available.</p>}
    {providers.data?.providers.map((item) => <div className="forge-list-item" key={item.id}>
      <strong>{item.id} · {item.kind}</strong><span>{item.available ? 'Configured' : 'Credential unavailable'}</span>
    </div>)}
    {providers.data?.providers.some((item) => item.available) && <><ModelPicker data={providers.data} value={selection} set={setSelection} />
      <button className="button secondary" disabled={!selection || action.busy || !writable} onClick={() => void action.act(async () => {
        setHealth(await write(route(workspace, '/ai/providers/health'), 'POST', selection))
      })}>Check provider health</button></>}
    {health && <p role="status">{health.status}{health.error && ` · ${health.error.message}`}</p>}
    <h3>Workspace token usage</h3>
    {usage.data?.length === 0 && <p className="muted">No AI requests have been recorded.</p>}
    {usage.data?.map((item) => <div className="forge-list-item" key={`${item.provider}/${item.model}`}>
      <strong>{item.model} · {item.requests} requests</strong>
      <span>{item.input_tokens ?? '—'} in · {item.output_tokens ?? '—'} out · {dollars(item.estimated_cost)}</span>
    </div>)}
  </section>
}

function History({ workspace, kind, choose }: { workspace: string; kind: string; choose: (record: RecordView) => void }) {
  const items = useQuery({ queryKey: [...workspaceKey(workspace), 'ai-history', kind],
    queryFn: ({ signal }) => request<RecordView[]>(route(workspace, `/ai/history?kind=${kind}`), { signal }) })
  return <section className="panel studio-panel"><h2>{kind === 'generation' ? 'Prompt history' : 'Agent history'}</h2>
    {items.isPending && <p role="status">Loading history…</p>}
    {items.error && <Alert error={items.error} />}
    {items.data?.length === 0 && <p className="muted">No requests yet.</p>}
    {items.data?.map((item) => <button className="forge-list-item studio-history" key={item.id} onClick={() => choose(item)}>
      <strong>{String(item.request.prompt ?? item.kind).slice(0, 85)}</strong><span>{item.status.replaceAll('_', ' ')} · {formatDateTime(item.created_at)}</span>
    </button>)}
  </section>
}

function ProposalPreview({ raw }: { raw: string }) {
  const kinds = useQuery({ queryKey: ['forge-library'], queryFn: ({ signal }) => builderApi.nodes(signal) })
  const [selected, select] = useState<string[]>([])
  const [edge, setEdge] = useState<number | null>(null)
  let graph
  try {
    graph = parseGraph(raw)
  } catch {
    return <p className="forge-issue">Correct the workflow JSON to preview it.</p>
  }
  if (!kinds.data) return null
  return <section className="studio-preview" aria-label="Proposed workflow graph">
    <ReactFlowProvider><GraphCanvas graph={graph} library={new Map(kinds.data.map((item) => [item.type, item]))}
      issues={[]} selected={selected} selectedEdge={edge} statuses={new Map()} writable={false}
      onSelect={select} onEdge={setEdge} onConnect={() => {}} onMove={() => {}} onDropNode={() => {}} /></ReactFlowProvider>
  </section>
}

export function WorkflowStudio() {
  const workspace = useWorkspace()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const optimizationId = search.get('optimize')
  const providers = useProviders(workspace.id)
  const action = useAction()
  const [selection, setSelection] = useState<Selection>()
  const [prompt, setPrompt] = useState('')
  const [entry, setEntry] = useState<RecordView>()
  const [name, setName] = useState('')
  const [graph, setGraph] = useState('')
  const [explanation, setExplanation] = useState<RecordView>()
  const writable = canEdit(workspace)
  const optimizer = useQuery({ queryKey: [...workspaceKey(workspace.id), 'optimizer', optimizationId], enabled: Boolean(optimizationId),
    queryFn: ({ signal }) => request<Optimization>(route(workspace.id, `/workflows/${optimizationId}/optimize`), { signal }) })
  function load(item: RecordView) {
    setEntry(item)
    if (item.result?.graph) {
      setName(String(item.result.name ?? 'Workflow proposal'))
      setGraph(JSON.stringify(item.result.graph, null, 2))
    } else { setName(''); setGraph('') }
  }
  return <>
    <header className="page-header"><div><h1>AI Workflow Studio</h1><p>Draft a workflow from a prompt or review graph optimization findings.</p></div><Sparkles size={25} /></header>
    <div className="studio-grid">
      <div className="studio-stack">
        {optimizationId && <section className="panel studio-panel"><h2>Workflow optimization</h2>
          {optimizer.error && <Alert error={optimizer.error} />}
          {optimizer.isPending && <p role="status">Analyzing graph…</p>}
          {optimizer.data?.issues.map((issue, index) => <p role="alert" key={index}>{issue.message}</p>)}
          {optimizer.data?.findings.map((finding, index) => <div className="forge-list-item" key={index}>
            <strong>{finding.nodes.join(', ')}</strong><span>{finding.message}</span></div>)}
          {optimizer.data && !optimizer.data.issues.length && !optimizer.data.findings.length && <p className="muted">No optimization findings for this draft.</p>}
          <button className="button secondary" disabled={!selection || action.busy || !writable} onClick={() => void action.act(async () => {
            setExplanation(await write(route(workspace.id, `/workflows/${optimizationId}/optimize`), 'POST', selection))
          })}>Explain findings with AI</button>
          {explanation && <><Outcome entry={explanation} /><p>{String(explanation.result?.explanation ?? '')}</p>
            {Array.isArray(explanation.result?.suggestions) && <ul>{explanation.result.suggestions.map((value, i) => <li key={i}>{String(value)}</li>)}</ul>}</>}
          <Link className="back-link" to={`/workflows/${optimizationId}/builder`}>Back to builder</Link>
        </section>}
        <section className="panel studio-panel"><h2>Generate workflow</h2>
          {action.error && <Alert error={action.error} />}
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            if (!selection) return
            void action.act(async () => {
              load(await write(route(workspace.id, '/ai/generate'), 'POST', { ...selection, prompt }))
              await cache.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
            })
          }}>
            <ModelPicker data={providers.data} value={selection} set={setSelection} />
            <label className="forge-field"><span>Describe your workflow</span><textarea required minLength={4} maxLength={10000} rows={6}
              placeholder="Every morning, retrieve sales, create a PDF report, and email it." value={prompt} onChange={(event) => setPrompt(event.target.value)} /></label>
            <button className="button primary" disabled={!writable || !selection || action.busy || prompt.trim().length < 4}><Sparkles size={16} />
              {action.busy ? 'Working…' : 'Generate draft proposal'}</button>
          </form>
        </section>
        {entry && <section className="panel studio-panel"><h2>Review workflow proposal</h2><Outcome entry={entry} />
          {entry.result && <>
            <p>{String(entry.result.explanation ?? '')}</p>
            {Array.isArray(entry.result.issues) && entry.result.issues.length > 0 && <ul>{(entry.result.issues as Finding[]).map((issue, i) => <li className="forge-issue" key={i}>{issue.message}</li>)}</ul>}
            {Array.isArray(entry.result.assumptions) && entry.result.assumptions.map((value, i) => <p className="muted" key={i}>{String(value)}</p>)}
            {Array.isArray(entry.result.schedules) && entry.result.schedules.length > 0 && <details>
              <summary>Suggested deployments</summary><pre className="json-block">{JSON.stringify(entry.result.schedules, null, 2)}</pre>
            </details>}
            <label className="forge-field"><span>Draft name</span><input value={name} onChange={(event) => setName(event.target.value)} /></label>
            <ProposalPreview raw={graph} />
            <label className="forge-field"><span>Workflow preview (JSON)</span><textarea spellCheck={false} rows={14} value={graph} onChange={(event) => setGraph(event.target.value)} /></label>
            <button className="button primary" disabled={!writable || action.busy || !name.trim()} onClick={() => void action.act(async () => {
              const created = await write<Workflow>(route(workspace.id, `/ai/history/${entry.id}/draft`), 'POST', {
                name, description: 'Draft reviewed in AI Workflow Studio', graph: parseGraph(graph),
              })
              await cache.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
              navigate(`/workflows/${created.id}/builder`)
            })}><Check size={16} /> Save as draft</button>
          </>}
        </section>}
      </div>
      <div className="studio-stack"><ProviderSettings workspace={workspace.id} writable={writable} /><History workspace={workspace.id} kind="generation" choose={load} /></div>
    </div>
  </>
}

export function AgentStudio() {
  const workspace = useWorkspace()
  const writable = canEdit(workspace)
  const cache = useQueryClient()
  const providers = useProviders(workspace.id)
  const action = useAction()
  const [selection, setSelection] = useState<Selection>()
  const [spec, setSpec] = useState(initialAgent)
  const [schema, setSchema] = useState('')
  const [selected, setSelected] = useState<Agent>()
  const [record, setRecord] = useState<RecordView>()
  const [prompt, setPrompt] = useState('')
  const [context, setContext] = useState('{}')
  const items = useQuery({ queryKey: [...workspaceKey(workspace.id), 'agents'],
    queryFn: ({ signal }) => request<Agent[]>(route(workspace.id, '/agents'), { signal }) })
  const versions = useQuery({ queryKey: [...workspaceKey(workspace.id), 'agent-versions', selected?.id], enabled: Boolean(selected),
    queryFn: ({ signal }) => request<Agent[]>(route(workspace.id, `/agents/${selected!.id}/versions`), { signal }) })
  function load(agent?: Agent) {
    setSelected(agent)
    setSpec(agent?.spec ?? initialAgent)
    setSelection(agent?.spec)
    setSchema(agent?.spec.output_schema ? JSON.stringify(agent.spec.output_schema, null, 2) : '')
  }
  return <>
    <header className="page-header"><div><h1>Agent Studio</h1><p>Version agent instructions and review approved tool calls.</p></div><Bot size={26} /></header>
    <div className="studio-grid">
      <div className="studio-stack">
        <section className="panel studio-panel"><h2>Agent configuration</h2>
          {(action.error ?? items.error ?? versions.error) && <Alert error={(action.error ?? items.error ?? versions.error)!} />}
          <label className="forge-field"><span>Agent</span><select value={selected?.id ?? ''} onChange={(event) => load(items.data?.find((item) => item.id === event.target.value))}>
            <option value="">New agent</option>{items.data?.map((item) => <option key={item.id} value={item.id}>{item.spec.name} · v{item.version}</option>)}
          </select></label>
          {selected && <label className="forge-field"><span>Version</span><select value={selected.version}
            onChange={(event) => load(versions.data?.find((item) => item.version === Number(event.target.value)))}>
            {(versions.data ?? [selected]).map((item) => <option value={item.version} key={item.version_id}>Version {item.version}</option>)}
          </select></label>}
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            if (!selection) return
            void action.act(async () => {
              const result = await write<Agent>(route(workspace.id, selected ? `/agents/${selected.id}/versions` : '/agents'), 'POST', {
                ...spec, ...selection, output_schema: schema.trim() ? jsonObject(schema) : null,
              })
              await cache.invalidateQueries({ queryKey: workspaceKey(workspace.id) }); load(result)
            })
          }}>
            <ModelPicker data={providers.data} value={selection} set={setSelection} disabled={!writable} />
            <label className="forge-field"><span>Agent name</span><input required maxLength={100} value={spec.name} onChange={(event) => setSpec({ ...spec, name: event.target.value })} /></label>
            <label className="forge-field"><span>Description</span><input maxLength={500} value={spec.description} onChange={(event) => setSpec({ ...spec, description: event.target.value })} /></label>
            <label className="forge-field"><span>System instructions</span><textarea required maxLength={4000} rows={5} value={spec.instructions} onChange={(event) => setSpec({ ...spec, instructions: event.target.value })} /></label>
            <div className="studio-numbers">
              {([['temperature', 'Temperature', 0, 1.5, 0.05], ['max_output', 'Output token limit', 64, 2400, 1],
                 ['token_budget', 'Total token budget', 2048, 32000, 1], ['timeout', 'Deadline (seconds)', 3, 90, 1],
                 ['max_tool_calls', 'Tool call limit', 0, 5, 1]] as const).map(([key, label, min, max, step]) =>
                <label className="forge-field" key={key}><span>{label}</span><input type="number" required {...{ min, max, step }}
                  value={spec[key]} onChange={(event) => setSpec({ ...spec, [key]: event.target.valueAsNumber })} /></label>)}
            </div>
            <label className="forge-field"><span>Output JSON Schema</span><textarea rows={5} spellCheck={false} value={schema} onChange={(event) => setSchema(event.target.value)} /></label>
            <fieldset className="studio-tools"><legend>Approved tools</legend>
              {Object.entries(providers.data?.tools ?? {}).map(([tool, item]) => <label key={tool}>
                <input type="checkbox" checked={spec.tools.includes(tool)} onChange={(event) => setSpec({ ...spec,
                  tools: event.target.checked ? [...spec.tools, tool] : spec.tools.filter((name) => name !== tool),
                })} /><span>{tool.replaceAll('_', ' ')}{item.requires_approval && ' · approval required'}<small>{item.description}</small></span>
              </label>)}
              <label><input type="checkbox" checked={spec.approval_all_tools} onChange={(event) => setSpec({ ...spec, approval_all_tools: event.target.checked })} />
                <span>Require approval for every tool call</span></label>
            </fieldset>
            <button className="button primary" disabled={!writable || !selection || action.busy}>{selected ? 'Publish agent version' : 'Create agent'}</button>
          </form>
        </section>
        {selected && <section className="panel studio-panel"><h2>Run {selected.spec.name} · v{selected.version}</h2>
          <form className="forge-dialog" onSubmit={(event) => {
            event.preventDefault()
            void action.act(async () => {
              setRecord(await write(route(workspace.id, `/agents/${selected.id}/runs`), 'POST', {
                version: selected.version, prompt, context: JSON.parse(context),
              }))
              await cache.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
            })
          }}>
            <label className="forge-field"><span>Task prompt</span><textarea rows={4} required maxLength={6000} value={prompt} onChange={(event) => setPrompt(event.target.value)} /></label>
            <label className="forge-field"><span>Untrusted context (JSON)</span><textarea rows={4} value={context} onChange={(event) => setContext(event.target.value)} /></label>
            <button className="button primary" disabled={!writable || action.busy}>{action.busy ? 'Working…' : 'Run selected version'}</button>
          </form>
        </section>}
        {record && <section className="panel studio-panel"><h2>Agent result</h2><Outcome entry={record} />
          {record.result && <pre className="json-block">{record.result.text ? String(record.result.text) : JSON.stringify(record.result.output, null, 2)}</pre>}
          {record.pending && <><p>Review the requested tool and exact arguments.</p>
            <strong>{record.pending.function.name}</strong><pre className="json-block">{record.pending.function.arguments}</pre>
            <div className="forge-actions">{[true, false].map((approved) => <button key={String(approved)} className={`button ${approved ? 'primary' : 'secondary'}`}
              disabled={action.busy || !writable} onClick={() => void action.act(async () => {
                setRecord(await write(route(workspace.id, `/ai/history/${record.id}/approval`), 'POST', { approved }))
                await cache.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
              })}>{approved ? 'Approve tool call' : 'Reject tool call'}</button>)}</div></>}
        </section>}
      </div>
      <div className="studio-stack"><ProviderSettings workspace={workspace.id} writable={writable} /><History workspace={workspace.id} kind="agent" choose={setRecord} /></div>
    </div>
  </>
}

export function DiagnosisDialog({ workspace, run, close }: { workspace: string; run: string; close: () => void }) {
  const providers = useProviders(workspace)
  const [selection, setSelection] = useState<Selection>()
  const [result, setResult] = useState<RecordView>()
  const action = useAction()
  return <Modal title="Analyze execution failure" onClose={close}><div className="forge-dialog">
    <p>Send redacted error details, log excerpts, and the published graph to the selected provider.</p>
    {action.error && <Alert error={action.error} />}
    <ModelPicker data={providers.data} value={selection} set={setSelection} />
    <button className="button primary" disabled={!selection || action.busy} onClick={() => void action.act(async () => {
      setResult(await write(route(workspace, `/executions/${run}/analyze`), 'POST', selection))
    })}>{action.busy ? 'Analyzing…' : 'Request analysis'}</button>
    {result && <Outcome entry={result} />}
    {result?.result && <><p>{String(result.result.explanation ?? '')}</p>
      {['possible_causes', 'suggestions', 'logs'].map((field) => {
        const data = result.result?.[field]
        return Array.isArray(data) && data.length > 0 && <details key={field}><summary>{field.replaceAll('_', ' ')}</summary>
          <pre>{data.map((item) => typeof item === 'string' ? item : JSON.stringify(item)).join('\n')}</pre></details>
      })}
      <h3><GitBranch size={15} /> Proposed changes</h3>
      <pre>{String(result.result.diff || 'No validated configuration changes proposed.')}</pre></>}
  </div></Modal>
}
