import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Modal, formatDateTime } from '../components'
import { executionApi } from '../execution-api'
import type { Json, JsonObject } from '../execution-api'
import { builderApi, fileUrl } from './api'
import type { ScheduleOptions, Trigger, WebhookOptions } from './api'
import { parseGraph } from './model'
import type { Graph, NodeSpec } from './model'

export function jsonObject(raw: string): JsonObject {
  const data = JSON.parse(raw)
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Enter a JSON object.')
  return data
}

function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error>()
  async function act(job: () => Promise<unknown>) {
    setError(undefined); setBusy(true)
    try { await job() } catch (issue) { setError(issue instanceof Error ? issue : new Error('The operation failed.')) }
    finally { setBusy(false) }
  }
  return { busy, error, act }
}

type Common = { workspace: string; id: string; close: () => void }
export function VersionsDialog({ workspace, id, close, writable, restore }: Common & { writable: boolean; restore: (graph: Graph) => void }) {
  const versions = useInfiniteQuery({
    queryKey: ['forge-versions', workspace, id], initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => executionApi.versions(workspace, id, pageParam, signal),
    getNextPageParam: (last, pages) => last.length === 50 ? pages.length * 50 : undefined,
  })
  const action = useAction()
  const [selected, setSelected] = useState<{ version: number; graph: Graph }>()
  return <Modal title="Version history" onClose={close}><div className="forge-dialog">
    <p>Published versions are immutable. Restore a version to edit it as the current draft.</p>
    {(action.error ?? versions.error) && <Alert error={(action.error ?? versions.error)!} />}
    {versions.isPending && <p role="status">Loading versions…</p>}
    {versions.data?.pages[0].length === 0 && <p>No published versions yet.</p>}
    {versions.data?.pages.flat().map((version) => <button className="forge-list-item" key={version.id} disabled={action.busy} onClick={() => void action.act(async () => {
      const item = await executionApi.version(workspace, id, version.number)
      setSelected({ version: item.number, graph: parseGraph(JSON.stringify(item.definition)) })
    })}><strong>Version {version.number}</strong><span>{formatDateTime(version.created_at)}</span></button>)}
    {versions.hasNextPage && <button className="button secondary" disabled={versions.isFetchingNextPage} onClick={() => void versions.fetchNextPage()}>Load earlier versions</button>}
    {selected && <><h3>Version {selected.version}</h3><pre>{JSON.stringify(selected.graph, null, 2)}</pre>
      {writable && <button className="button primary" onClick={() => { restore(selected.graph); close() }}>Restore version {selected.version}</button>}</>}
  </div></Modal>
}

export function RunDialog({ workspace, id, close, latest, started }: Common & { latest: number; started: (id: string) => void }) {
  const [version, setVersion] = useState(latest)
  const [input, setInput] = useState('{}')
  const [key, setKey] = useState(() => crypto.randomUUID())
  const action = useAction()
  return <Modal title="Run workflow" onClose={close}><form className="forge-dialog" onSubmit={(event) => {
    event.preventDefault()
    void action.act(async () => {
      const result = await executionApi.start(workspace, id, version, jsonObject(input), key)
      started(result.id); close()
    })
  }}>
    {action.error && <Alert error={action.error} />}
    <label className="forge-field"><span>Published version</span><input type="number" required min={1} max={latest} value={version || ''}
      onChange={(event) => { setVersion(event.target.valueAsNumber); setKey(crypto.randomUUID()) }} /></label>
    <label className="forge-field"><span>Workflow inputs (JSON)</span><textarea rows={6} value={input}
      onChange={(event) => { setInput(event.target.value); setKey(crypto.randomUUID()) }} /></label>
    <button type="submit" className="button primary" disabled={action.busy}>{action.busy ? 'Starting…' : 'Start execution'}</button>
  </form></Modal>
}

export function TestDialog({ workspace, id, close, node }: Common & { node: NodeSpec }) {
  const action = useAction()
  const [values, setValues] = useState('[]')
  const [input, setInput] = useState('{}')
  const [result, setResult] = useState<Awaited<ReturnType<typeof builderApi.test>>>()
  return <Modal title="Test node" onClose={close}><form className="forge-dialog" onSubmit={(event) => {
    event.preventDefault()
    void action.act(async () => {
      setResult(undefined)
      const upstream: Json = JSON.parse(values)
      if (!Array.isArray(upstream)) throw new Error('Incoming values must be a JSON array.')
      setResult(await builderApi.test(workspace, id, node, upstream, jsonObject(input)))
    })
  }}>
    <p>{node.label || node.id} runs in isolation with the sample values below.</p>
    {action.error && <Alert error={action.error} />}
    <label className="forge-field"><span>Incoming values (JSON array)</span><textarea rows={4} value={values} onChange={(event) => setValues(event.target.value)} /></label>
    <label className="forge-field"><span>Workflow inputs (JSON object)</span><textarea rows={4} value={input} onChange={(event) => setInput(event.target.value)} /></label>
    <button className="button primary" disabled={action.busy}>{action.busy ? 'Testing…' : 'Run test'}</button>
    {result && <><h3>Test output</h3><pre data-testid="test-output">{JSON.stringify(result.output, null, 2)}</pre>
      {result.logs.map((log, index) => <p key={index}>{log.level} · {log.message}</p>)}</>}
  </form></Modal>
}

export function SchemaDialog({ graph, apply, close, writable }: { graph: Graph; apply: (graph: Graph) => void; close: () => void; writable: boolean }) {
  const [inputs, setInputs] = useState(JSON.stringify(graph.input_schema, null, 2))
  const [outputs, setOutputs] = useState(JSON.stringify(graph.output_schema, null, 2))
  const action = useAction()
  return <Modal title="Workflow schemas" onClose={close}><form className="forge-dialog" onSubmit={(event) => {
    event.preventDefault()
    void action.act(async () => {
      apply(parseGraph(JSON.stringify({ ...graph, input_schema: jsonObject(inputs), output_schema: jsonObject(outputs) })))
      close()
    })
  }}>
    <p>Declare expected inputs and bind workflow outputs to a node ID and port.</p>
    {action.error && <Alert error={action.error} />}
    <label className="forge-field"><span>Input schema (JSON)</span><textarea rows={5} value={inputs} disabled={!writable} onChange={(event) => setInputs(event.target.value)} /></label>
    <label className="forge-field"><span>Output schema (JSON)</span><textarea rows={5} value={outputs} disabled={!writable} onChange={(event) => setOutputs(event.target.value)} /></label>
    {writable && <button className="button primary" disabled={action.busy}>Apply schemas</button>}
  </form></Modal>
}

export function FilesDialog({ workspace, close, writable }: Pick<Common, 'workspace' | 'close'> & { writable: boolean }) {
  const cache = useQueryClient()
  const action = useAction()
  const key = ['forge-files', workspace]
  const files = useQuery({ queryKey: key, queryFn: ({ signal }) => builderApi.files(workspace, signal) })
  return <Modal title="Workspace files" onClose={close}><div className="forge-dialog">
    <p>Upload up to 5 MiB per file. Workspace files can be used by file and SQLite nodes.</p>
    {(action.error ?? files.error) && <Alert error={(action.error ?? files.error)!} />}
    {writable && <label className="forge-field"><span>Upload a file</span><input type="file" disabled={action.busy} onChange={(event) => {
      const file = event.target.files?.[0]
      event.target.value = ''
      if (file) void action.act(async () => { await builderApi.upload(workspace, file); await cache.invalidateQueries({ queryKey: key }) })
    }} /></label>}
    {(action.busy || files.isPending) && <p role="status">{action.busy ? 'Uploading…' : 'Loading files…'}</p>}
    {files.data?.length === 0 && <p>No files in this workspace.</p>}
    {files.data?.map((file) => <a className="forge-list-item" key={file.id} href={fileUrl(workspace, file.id)}><strong>{file.name}</strong><span>{file.size.toLocaleString()} bytes</span></a>)}
  </div></Modal>
}

export function TriggersDialog({ workspace, id, close, latest, writable }: Common & { latest?: number; writable: boolean }) {
  const [version, setVersion] = useState(latest ?? 0)
  const [node, setNode] = useState('')
  const [inputs, setInputs] = useState('{}')
  const [secret, setSecret] = useState<Trigger>()
  const [schedule, setSchedule] = useState<ScheduleOptions>({ cron: '0 9 * * *', timezone: 'UTC', start_date: null, end_date: null, missed: 'coalesce', overlap: 'skip' })
  const [mode, setMode] = useState('interval')
  const [at, setAt] = useState('09:00')
  const [weekday, setWeekday] = useState(1)
  const [monthDay, setMonthDay] = useState(1)
  const [preview, setPreview] = useState<{ dates: string[]; timezone: string }>()
  const [method, setMethod] = useState('POST')
  const [signing, setSigning] = useState('')
  const [mapping, setMapping] = useState('{}')
  const [response, setResponse] = useState({ id_field: 'id', status_field: 'status', rate_limit: 30 })
  const [receipt, setReceipt] = useState<{ id: string; offset: number }>()
  const action = useAction()
  const cache = useQueryClient()
  const key = ['forge-triggers', workspace, id]
  const triggers = useQuery({ queryKey: key, queryFn: ({ signal }) => builderApi.triggers(workspace, id, signal) })
  const versionQuery = useQuery({ queryKey: ['forge-trigger-version', workspace, id, version],
    queryFn: ({ signal }) => executionApi.version(workspace, id, version, signal), enabled: version > 0 })
  const choices = (versionQuery.data?.definition.nodes as unknown as NodeSpec[] | undefined)?.filter((item) => ['webhook_trigger', 'schedule_trigger'].includes(item.type)) ?? []
  const kind = choices.find((item) => item.id === node)?.type
  const [hour, minute] = at.split(':').map(Number)
  const cron = mode === 'daily' ? `${minute} ${hour} * * *` : mode === 'weekly' ? `${minute} ${hour} * * ${weekday}`
    : mode === 'monthly' ? `${minute} ${hour} ${monthDay} * *` : schedule.cron
  const history = useQuery({ queryKey: [...key, 'history', receipt?.id, receipt?.offset],
    queryFn: ({ signal }) => builderApi.triggerHistory(workspace, id, receipt!.id, receipt!.offset, signal),
    enabled: Boolean(receipt), refetchInterval: 4000 })
  const error = action.error ?? triggers.error ?? versionQuery.error ?? history.error
  return <Modal title="Trigger deployments" onClose={close}><div className="forge-dialog">
    <p>Deploy a webhook or schedule from a published version.</p>
    {error && <Alert error={error} />}
    {writable && latest && <form className="forge-dialog" onSubmit={(event) => {
      event.preventDefault()
      void action.act(async () => {
        const webhook: WebhookOptions | undefined = kind === 'webhook_trigger'
          ? { method, input_mapping: jsonObject(mapping), ...response, github_signing: method === 'POST' ? signing || undefined : undefined } : undefined
        setSecret(await builderApi.deploy(workspace, id, version, node, kind === 'webhook_trigger' ? {} : jsonObject(inputs),
          { schedule: kind === 'schedule_trigger' && mode !== 'interval' ? { ...schedule, cron } : undefined, webhook }))
        await cache.invalidateQueries({ queryKey: key })
      })
    }}>
      <label className="forge-field"><span>Published version</span><input type="number" min={1} max={latest} required value={version || ''}
        onChange={(event) => { setVersion(event.target.valueAsNumber); setNode('') }} /></label>
      <label className="forge-field"><span>Trigger node</span><select value={node} required onChange={(event) => setNode(event.target.value)}>
        <option value="">Select a trigger</option>{choices.map((item) => <option key={item.id} value={item.id}>{item.label || item.id}</option>)}
      </select></label>
      {kind === 'schedule_trigger' && <>
        <label className="forge-field"><span>Schedule frequency</span><select value={mode} onChange={(event) => { setMode(event.target.value); setPreview(undefined) }}>
          <option value="interval">Node interval</option><option value="cron">Custom cron</option><option value="daily">Daily</option>
          <option value="weekly">Weekly</option><option value="monthly">Monthly</option>
        </select></label>
        {mode !== 'interval' && <>
          {mode === 'cron' ? <label className="forge-field"><span>Cron expression</span><input required value={schedule.cron} onChange={(event) => setSchedule({ ...schedule, cron: event.target.value })} /></label>
            : <label className="forge-field"><span>Local time</span><input type="time" required value={at} onChange={(event) => setAt(event.target.value)} /></label>}
          {mode === 'weekly' && <label className="forge-field"><span>Day of week</span><select value={weekday} onChange={(event) => setWeekday(+event.target.value)}>
            {['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'].map((label, day) => <option key={label} value={day}>{label}</option>)}
          </select></label>}
          {mode === 'monthly' && <label className="forge-field"><span>Day of month</span><input type="number" required min={1} max={31} value={monthDay} onChange={(event) => setMonthDay(+event.target.value)} /></label>}
          <label className="forge-field"><span>IANA time zone</span><input required value={schedule.timezone} onChange={(event) => setSchedule({ ...schedule, timezone: event.target.value })} /></label>
          <div className="forge-actions">
            <label className="forge-field"><span>Start date</span><input type="date" value={schedule.start_date ?? ''} onChange={(event) => setSchedule({ ...schedule, start_date: event.target.value || null })} /></label>
            <label className="forge-field"><span>End date</span><input type="date" value={schedule.end_date ?? ''} onChange={(event) => setSchedule({ ...schedule, end_date: event.target.value || null })} /></label>
          </div>
          <label className="forge-field"><span>Missed runs</span><select value={schedule.missed} onChange={(event) => setSchedule({ ...schedule, missed: event.target.value as ScheduleOptions['missed'] })}>
            <option value="coalesce">Run once</option><option value="skip">Skip missed times</option><option value="catch_up">Catch up over the last 24 hours</option>
          </select></label>
          <label className="forge-field"><span>Overlapping runs</span><select value={schedule.overlap} onChange={(event) => setSchedule({ ...schedule, overlap: event.target.value as ScheduleOptions['overlap'] })}>
            <option value="skip">Skip while a run is active</option><option value="allow">Allow overlap</option>
          </select></label>
          <button type="button" className="button secondary" onClick={() => void action.act(async () => {
            const { next } = await builderApi.previewSchedule(workspace, id, { ...schedule, cron })
            setPreview({ dates: next, timezone: schedule.timezone })
          })}>Preview next runs</button>
          {preview && <ul>{preview.dates.length ? preview.dates.map((date) => <li key={date}>{new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: preview.timezone }).format(new Date(date))}</li>)
            : <li>No runs within the schedule window.</li>}</ul>}
        </>}
        <label className="forge-field"><span>Configured inputs (JSON)</span><textarea rows={3} value={inputs} onChange={(event) => setInputs(event.target.value)} /></label>
      </>}
      {kind === 'webhook_trigger' && <>
        <label className="forge-field"><span>HTTP method</span><select value={method} onChange={(event) => setMethod(event.target.value)}>
          {['POST', 'GET', 'PUT', 'PATCH', 'DELETE'].map((verb) => <option key={verb}>{verb}</option>)}
        </select></label>
        {method === 'POST' && <label className="forge-field"><span>GitHub signing credential (optional)</span><input value={signing}
          onChange={(event) => setSigning(event.target.value)} /><small>The connection alias enables GitHub HMAC verification for this deployment.</small></label>}
        <label className="forge-field"><span>Request mapping (JSON Pointers)</span><textarea rows={3} value={mapping} onChange={(event) => setMapping(event.target.value)} />
          <small>Map inputs from /body or /query. An empty mapping uses the JSON body directly.</small></label>
        <div className="forge-actions">
          <label className="forge-field"><span>Execution ID response field</span><input required value={response.id_field} onChange={(event) => setResponse({ ...response, id_field: event.target.value })} /></label>
          <label className="forge-field"><span>Status response field</span><input required value={response.status_field} onChange={(event) => setResponse({ ...response, status_field: event.target.value })} /></label>
          <label className="forge-field"><span>Requests per minute</span><input type="number" required min={1} max={120} value={response.rate_limit} onChange={(event) => setResponse({ ...response, rate_limit: +event.target.value })} /></label>
        </div>
      </>}
      <button className="button primary" disabled={action.busy || !node}>Deploy trigger</button>
    </form>}
    {secret?.token && <><p>Copy this bearer token now. Redeploying rotates it.</p>
      <code>{location.origin}/api/v1/webhooks/{secret.id}</code><pre>{secret.token}</pre></>}
    {triggers.data?.map((item) => <div className="forge-list-item" key={item.id}>
      <div><strong>{item.node_id} · v{item.version}</strong><p>{item.kind} · {item.enabled ? 'enabled' : 'disabled'}</p>
        {item.kind === 'webhook' && <small>{item.options && 'method' in item.options ? item.options.method : 'POST'} /api/v1/webhooks/{item.id}</small>}
        {item.options && 'cron' in item.options && <p>{item.options.cron} · {item.options.timezone}</p>}
        {item.next_fire_at && item.enabled && <small>Next {formatDateTime(item.next_fire_at)}</small>}</div>
      <button className="button secondary small" onClick={() => setReceipt({ id: item.id, offset: 0 })}>History</button>
      {!item.enabled && item.kind === 'schedule' && writable && <button className="button secondary small" disabled={action.busy} onClick={() => void action.act(async () => {
        await builderApi.enableSchedule(workspace, id, item.id); await cache.invalidateQueries({ queryKey: key })
      })}>Enable</button>}
      {item.enabled && writable && <button className="button secondary small" disabled={action.busy} onClick={() => void action.act(async () => {
        await builderApi.disableTrigger(workspace, id, item.id); await cache.invalidateQueries({ queryKey: key })
      })}>Disable</button>}
    </div>)}
    {receipt && <section aria-label="Trigger history"><h3>Trigger history</h3>
      {history.isPending && <p role="status">Loading history…</p>}
      {history.data?.length === 0 && <p>No events for this deployment.</p>}
      {history.data?.map((entry) => <div className="forge-list-item" key={entry.id}>
        <span>{formatDateTime(entry.scheduled_at ?? entry.created_at)} · {entry.outcome}{entry.method && ` · ${entry.method}`}</span>
        {entry.execution_id && <Link to={`/executions/${entry.execution_id}`}>{entry.status ?? 'Execution'}</Link>}
      </div>)}
      {receipt.offset > 0 && <button className="button secondary small" onClick={() => setReceipt({ ...receipt, offset: receipt.offset - 50 })}>Newer</button>}
      {history.data?.length === 50 && <button className="button secondary small" onClick={() => setReceipt({ ...receipt, offset: receipt.offset + 50 })}>Older</button>}
    </section>}
  </div></Modal>
}
