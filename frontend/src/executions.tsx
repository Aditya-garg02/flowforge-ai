import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CircleStop, Play, Plus } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from './api'
import { Alert, ErrorPanel, formatDateTime, Loading, Missing, Modal } from './components'
import { active, executionApi } from './execution-api'
import type { Json, JsonObject, RunStatus, RunSummary, TaskStatus } from './execution-api'
import { Timeline, runKey, useExecutionStream } from './monitoring'
import { platformApi } from './platform-api'
import { canEdit, canOperate, useWorkspace } from './shell'
import { useToasts, workspaceKey } from './state'

const DiagnosisDialog = lazy(() => import('./ai-studio').then((module) => ({ default: module.DiagnosisDialog })))

function parseObject(source: string, label: string): JsonObject {
  let value: unknown
  try { value = JSON.parse(source) } catch { throw new Error(`${label} must be valid JSON.`) }
  if (value === null || typeof value !== 'object' || Array.isArray(value)) throw new Error(`${label} must be a JSON object.`)
  return value as JsonObject
}

const examples = [
  { path: 'conditional-report', label: 'Conditional report' },
  { path: 'parallel-summary', label: 'Parallel summary' },
  { path: 'https-status', label: 'HTTPS status (allowlist required)' },
]

export function Status({ status, cancelling = false }: { status: RunStatus | TaskStatus; cancelling?: boolean }) {
  return <span className={`badge run-status status-${status}`}><span aria-hidden />{cancelling ? 'Cancelling' : status}</span>
}

function isCancelling(run: RunSummary) { return active(run.status) && Boolean(run.cancel_requested_at) }

export function WorkflowExecution({ workflowId }: { workflowId: string }) {
  const workspace = useWorkspace()
  const writable = canEdit(workspace)
  const operational = canOperate(workspace)
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const toast = useToasts((state) => state.show)
  const key = [...workspaceKey(workspace.id), 'workflow-execution', workflowId]
  const [selectedVersion, setSelectedVersion] = useState<number>()
  const [showDefinition, setShowDefinition] = useState(false)
  const [publishOpen, setPublishOpen] = useState(false)
  const [runOpen, setRunOpen] = useState(false)
  const [startKey, setStartKey] = useState('')
  const [offset, setOffset] = useState(0)
  const versions = useInfiniteQuery({
    queryKey: [...key, 'versions'],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => executionApi.versions(workspace.id, workflowId, pageParam, signal),
    getNextPageParam: (last, pages) => last.length === 50 ? pages.length * 50 : undefined,
  })
  const availableVersions = versions.data?.pages.flat() ?? []
  const versionNumber = selectedVersion ?? availableVersions[0]?.number
  const definition = useQuery({
    queryKey: [...key, 'version', versionNumber], enabled: versionNumber !== undefined && (showDefinition || runOpen),
    queryFn: ({ signal }) => executionApi.version(workspace.id, workflowId, versionNumber!, signal),
  })
  const history = useQuery({
    queryKey: [...key, 'history', offset], queryFn: ({ signal }) => executionApi.history(workspace.id, workflowId, offset, signal),
    refetchInterval: (query) => query.state.data?.some((run) => active(run.status)) ? 1500 : false,
  })

  return <section className="panel execution-panel" aria-labelledby="execution-title">
    <div className="panel-header execution-header">
      <div><h2 id="execution-title">Execution</h2><p>Publish a version, then execute its saved definition.</p></div>
      {operational && <div className="execution-actions">
        {writable && <button className="button secondary" onClick={() => setPublishOpen(true)}><Plus size={16} aria-hidden /> Publish version</button>}
        {versionNumber !== undefined && <button className="button primary" onClick={() => { setStartKey(crypto.randomUUID()); setRunOpen(true) }}><Play size={15} aria-hidden /> Run workflow</button>}
      </div>}
    </div>
    {versions.isError && <ErrorPanel error={versions.error} retry={() => void versions.refetch()} />}
    {versions.isPending && <p className="muted" role="status">Loading versions…</p>}
    {versions.isSuccess && availableVersions.length === 0 && <p className="muted">No workflow versions yet.</p>}
    {versionNumber !== undefined && <div className="execution-actions version-controls">
      <label>Version <select value={versionNumber} onChange={(event) => setSelectedVersion(Number(event.target.value))}>
        {availableVersions.map((item) => <option key={item.id} value={item.number}>Version {item.number}</option>)}
      </select></label>
      <button className="button secondary" aria-expanded={showDefinition} onClick={() => setShowDefinition(!showDefinition)}>{showDefinition ? 'Hide definition' : 'View definition'}</button>
      {versions.hasNextPage && <button className="button secondary" disabled={versions.isFetching}
        onClick={() => void versions.fetchNextPage()}>Load older versions</button>}
    </div>}
    {showDefinition && <div>
      {definition.isError && <Alert error={definition.error} />}
      {definition.isFetching && <p className="muted" role="status">Loading definition…</p>}
      {definition.data && <JsonBlock value={definition.data.definition} />}
    </div>}
    <div className="history"><h3>Execution history</h3>
      {history.isError && <ErrorPanel error={history.error} retry={() => void history.refetch()} />}
      {history.isPending && <p className="muted" role="status">Loading executions…</p>}
      {history.data?.length === 0 && <p className="muted">{offset === 0 ? 'No executions yet.' : 'No executions on this page.'}</p>}
      {!!history.data?.length && <ul className="run-list">{history.data.map((run) => <li key={run.id}>
        <Link to={`/executions/${run.id}`}><strong>Version {run.version}</strong><span>{formatDateTime(run.created_at)}</span><span className="run-id">{run.id.slice(0, 8)}</span></Link>
        <Status status={run.status} cancelling={isCancelling(run)} />
      </li>)}</ul>}
      {(offset > 0 || history.data?.length === 10) && <div className="execution-actions">
        <button className="button secondary" disabled={offset === 0} onClick={() => setOffset(offset - 10)}>Previous</button>
        <button className="button secondary" disabled={history.data?.length !== 10} onClick={() => setOffset(offset + 10)}>Next</button>
      </div>}
    </div>
    {publishOpen && <JsonAction title="Publish workflow version" label="Definition JSON" action="Publish version"
      initial={'{\n  "nodes": [{ "id": "start", "type": "manual_trigger" }]\n}'} close={() => setPublishOpen(false)}
      loadExamples submit={async (data) => {
        const published = await executionApi.publish(workspace.id, workflowId, data)
        await queryClient.invalidateQueries({ queryKey: [...key, 'versions'] })
        setSelectedVersion(published.number)
        toast(`Version ${published.number} published`)
        setPublishOpen(false)
      }} />}
    {runOpen && versionNumber !== undefined && <JsonAction title={`Run version ${versionNumber}`} label="Workflow input JSON" action="Start execution"
      initial="{}" close={() => setRunOpen(false)}
      help={definition.data?.definition.input_schema ? `Input schema\n${JSON.stringify(definition.data.definition.input_schema, null, 2)}` : undefined}
      submit={async (data) => {
        const started = await executionApi.start(workspace.id, workflowId, versionNumber, data, startKey)
        void queryClient.invalidateQueries({ queryKey: [...key, 'history'] })
        navigate(`/executions/${started.id}`)
      }} />}
  </section>
}

function JsonAction({ title, label, action, initial, close, submit, help, loadExamples = false }: {
  title: string; label: string; action: string; initial: string; close: () => void;
  submit: (value: JsonObject) => Promise<void>; help?: string; loadExamples?: boolean;
}) {
  const [source, setSource] = useState(initial)
  const load = useMutation({ mutationFn: async (path: string) => {
    const response = await fetch(`/examples/${path}.json`)
    if (!response.ok) throw new Error('The example could not be loaded.')
    return response.json()
  }, onSuccess: (data) => setSource(JSON.stringify(data, null, 2)) })
  const mutation = useMutation({ mutationFn: (raw: string) => submit(parseObject(raw, label)) })
  function send(event: FormEvent) { event.preventDefault(); mutation.mutate(source) }
  return <Modal title={title} onClose={() => { if (!mutation.isPending) close() }}>
    <form className="field-stack" onSubmit={send}>
      {loadExamples && <label>Load sample<select value="" onChange={(event) => load.mutate(event.target.value)} disabled={load.isPending || mutation.isPending}>
        <option value="" disabled>Choose a sample workflow</option>
        {examples.map((example) => <option key={example.path} value={example.path}>{example.label}</option>)}
      </select></label>}
      {help && <pre className="json-block">{help}</pre>}
      <label>{label}<textarea className="json-input" rows={loadExamples ? 12 : 5} spellCheck={false} required
        value={source} onChange={(event) => setSource(event.target.value)} disabled={mutation.isPending} /></label>
      {(mutation.error || load.error) && <Alert error={(mutation.error || load.error)!} />}
      <div className="form-actions">
        <button className="button secondary" type="button" onClick={close} disabled={mutation.isPending}>Close</button>
        <button className="button primary" type="submit" disabled={mutation.isPending || load.isPending}>{mutation.isPending ? 'Submitting…' : action}</button>
      </div>
    </form>
  </Modal>
}

function JsonBlock({ value }: { value: Json }) { return <pre className="json-block">{JSON.stringify(value, null, 2)}</pre> }

export function ExecutionPage() {
  const workspace = useWorkspace()
  const { id = '' } = useParams()
  const queryClient = useQueryClient()
  const [selectedTask, setSelectedTask] = useState<string>()
  const [confirm, setConfirm] = useState(false)
  const [diagnose, setDiagnose] = useState(false)
  const [retryTarget, setRetryTarget] = useState<{ node?: string } | null>(null)
  const key = runKey(workspace.id, id)
  const monitor = useExecutionStream(workspace.id, id)
  const run = useQuery({
    queryKey: key, queryFn: ({ signal }) => executionApi.inspect(workspace.id, id, signal),
    refetchInterval: (query) => !monitor.online && query.state.data && active(query.state.data.status) ? 1500 : false,
  })
  const node = selectedTask ?? run.data?.tasks[0]?.node_id
  const task = useQuery({
    queryKey: [...key, 'task', node, run.data?.tasks.find((item) => item.node_id === node)?.status],
    queryFn: ({ signal }) => executionApi.task(workspace.id, id, node!, signal), enabled: Boolean(node),
    refetchInterval: run.data && active(run.data.status) ? 1500 : false,
  })
  const cancel = useMutation({ mutationFn: () => executionApi.cancel(workspace.id, id), onSuccess: () => {
    void queryClient.invalidateQueries({ queryKey: [...workspaceKey(workspace.id), 'workflow-execution', run.data?.workflow_id] })
    void queryClient.invalidateQueries({ queryKey: key })
    setConfirm(false)
  } })
  const change = useMutation({
    mutationFn: ({ action, node }: { action: 'pause' | 'resume' | 'retry'; node?: string }) => executionApi.changeRun(workspace.id, id, action, node),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
      setRetryTarget(null)
    },
  })
  const approvalKey = [...key, 'approvals']
  const approvals = useQuery({ queryKey: approvalKey, enabled: Boolean(run.data),
    queryFn: ({ signal }) => platformApi.approvals(workspace.id, id, signal),
    refetchInterval: run.data && active(run.data.status) ? 1200 : false })
  const decide = useMutation({ mutationFn: ({ approval, approved }: { approval: string; approved: boolean }) =>
    platformApi.decide(workspace.id, id, approval, approved),
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: key }) } })
  const canDecide = ['owner', 'admin', 'operator'].includes(workspace.role)
  if (run.isPending) return <Loading label="Loading execution" />
  if (run.isError) return run.error instanceof ApiError && [404, 422].includes(run.error.status)
    ? <Missing title="Execution not found" /> : <ErrorPanel error={run.error} retry={() => void run.refetch()} />
  const data = run.data
  return <>
    <Link className="back-link" to={`/workflows/${data.workflow_id}`}><ArrowLeft size={16} aria-hidden /> Back to workflow</Link>
    <header className="page-header"><div><h1>Execution {data.id.slice(0, 8)}</h1><p>Version {data.version} · {formatDateTime(data.created_at)}</p></div>
      <div className="execution-actions"><Status status={data.status} cancelling={isCancelling(data)} />
        {canOperate(workspace) && (data.status === 'pending' || data.status === 'running') && <button className="button secondary"
          disabled={change.isPending} onClick={() => change.mutate({ action: 'pause' })}>Pause</button>}
        {canOperate(workspace) && data.status === 'paused' && <button className="button primary"
          disabled={change.isPending} onClick={() => change.mutate({ action: 'resume' })}>Resume</button>}
        {canOperate(workspace) && data.status === 'failed' && data.tasks.some((item) => item.status === 'failed') &&
          <button className="button secondary" onClick={() => { change.reset(); setRetryTarget({}) }}>Restart failed sections</button>}
        {canEdit(workspace) && data.tasks.some((item) => item.status === 'failed') && <button className="button secondary" onClick={() => setDiagnose(true)}>Analyze failure</button>}
        {canOperate(workspace) && active(data.status) && !data.cancel_requested_at && <button className="button danger-outline" onClick={() => setConfirm(true)}><CircleStop size={16} aria-hidden /> Cancel execution</button>}
      </div>
    </header>
    {data.error && <Alert error={new Error(data.error.message)} />}
    {change.error && !retryTarget && <Alert error={change.error} />}
    <Timeline run={data} snapshot={monitor.snapshot} online={monitor.online} select={setSelectedTask} />
    {(approvals.error ?? decide.error) && <Alert error={(approvals.error ?? decide.error)!} />}
    {Boolean(approvals.data?.length) && <section className="panel execution-panel approval-panel" aria-label="Human approvals">
      <h2>Human approvals</h2>
      {approvals.data?.map((item) => <div className="forge-list-item platform-wrap" key={item.id}>
        <div><strong>{item.node_id} · {item.status}</strong><p>{item.prompt}</p></div>
        {item.status === 'pending' && canDecide && <div className="forge-actions">
          <button className="button primary" disabled={decide.isPending} onClick={() => decide.mutate({ approval: item.id, approved: true })}>Approve operation</button>
          <button className="button danger-outline" disabled={decide.isPending} onClick={() => decide.mutate({ approval: item.id, approved: false })}>Deny operation</button>
        </div>}
      </div>)}
    </section>}
    <div className="execution-grid">
      <section className="panel execution-panel"><h2>Tasks</h2>
        {data.tasks.length === 0 && <p className="muted">No task records for this execution.</p>}
        <ul className="task-list">{data.tasks.map((item) => <li key={item.node_id}>
          <button aria-pressed={node === item.node_id} onClick={() => setSelectedTask(item.node_id)}><strong>{item.node_id}</strong><Status status={item.status} /></button>
        </li>)}</ul>
      </section>
      {node && <section className="panel execution-panel task-inspection"><h2>{node}</h2>
        {task.isPending && <p className="muted" role="status">Loading task…</p>}
        {task.isError && <ErrorPanel error={task.error} retry={() => void task.refetch()} />}
        {task.data && <>
          <p className="muted">Attempt {task.data.attempt} · {monitor.snapshot?.retries[node] ?? Math.max(0, task.data.attempt - 1)} retries
            {task.data.started_at ? ` · Started ${formatDateTime(task.data.started_at)}` : ''}
            {task.data.finished_at ? ` · Finished ${formatDateTime(task.data.finished_at)}` : ''}</p>
          {task.data.retry_due_at && <p className="muted">Eligible to retry at {formatDateTime(task.data.retry_due_at)}</p>}
          {task.data.error && <Alert error={new Error(task.data.error.message)} />}
          {canOperate(workspace) && data.status === 'failed' && task.data.status === 'failed' &&
            <button className="button secondary" onClick={() => { change.reset(); setRetryTarget({ node }) }}>Retry task</button>}
          {task.data.dispatches.length > 0 && <><h3>Delivery attempts</h3>
            <ul className="node-logs">{task.data.dispatches.map((attempt) => <li key={attempt.id}>
              <p>Attempt {attempt.attempt} · {attempt.queue} · {attempt.outcome ?? (attempt.claimed_at ? 'Running' : 'Waiting')}</p>
              <small>{attempt.worker_name ?? 'Awaiting assignment'} · {attempt.publish_count} broker {attempt.publish_count === 1 ? 'publication' : 'publications'}</small>
              {attempt.dead_lettered_at && <p className="muted">Dead-lettered{attempt.error ? ` · ${attempt.error.message}` : ''}</p>}
            </li>)}</ul>
          </>}
          <h3>Node logs</h3>
          {task.data.logs.length ? <ul className="node-logs">{task.data.logs.map((entry) => <li key={entry.id}>
            <small>{entry.event} · {entry.level} · Attempt {entry.attempt} · {formatDateTime(entry.created_at)}</small><p>{entry.message}</p>
          </li>)}</ul> : <p className="muted">No logs for this task yet.</p>}
          {task.data.input_values !== null && <><h3>Task inputs</h3><JsonBlock value={task.data.input_values} /></>}
          {task.data.output_data !== null && <><h3>Task output</h3><JsonBlock value={task.data.output_data} /></>}
        </>}
      </section>}
    </div>
    <section className="panel execution-panel run-data"><h2>Workflow data</h2>
      <details><summary>Input</summary><JsonBlock value={data.input_data} /></details>
      {data.output_data !== null && <details open><summary>Output</summary><JsonBlock value={data.output_data} /></details>}
    </section>
    {confirm && <Modal title="Cancel execution?" onClose={() => { if (!cancel.isPending) setConfirm(false) }}>
      <p className="delete-message">The worker will stop unfinished tasks.</p>
      {cancel.error && <Alert error={cancel.error} />}
      <div className="form-actions"><button className="button secondary" onClick={() => setConfirm(false)} disabled={cancel.isPending}>Keep running</button>
        <button className="button danger" onClick={() => cancel.mutate()} disabled={cancel.isPending}>{cancel.isPending ? 'Requesting…' : 'Cancel execution'}</button></div>
    </Modal>}
    {diagnose && <Suspense fallback={<Loading label="Loading analysis studio" />}>
      <DiagnosisDialog workspace={workspace.id} run={id} close={() => setDiagnose(false)} />
    </Suspense>}
    {retryTarget && <Modal title={retryTarget.node ? `Retry ${retryTarget.node}?` : 'Restart failed sections?'} onClose={() => { if (!change.isPending) setRetryTarget(null) }}>
      <p className="delete-message">The worker will reuse unaffected checkpoints and recompute tasks that depend on the restart.</p>
      {change.error && <Alert error={change.error} />}
      <div className="form-actions"><button className="button secondary" disabled={change.isPending} onClick={() => setRetryTarget(null)}>Close</button>
        <button className="button primary" disabled={change.isPending} onClick={() => change.mutate({ action: 'retry', node: retryTarget.node })}>Restart</button></div>
    </Modal>}
  </>
}
