import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { request, write } from './api'
import { Alert, ErrorPanel, formatDateTime, Loading } from './components'
import { useWorkspace } from './shell'

const scenarios = {
  baseline: 'Baseline', network_delay: 'Simulated network delay', failure: 'Task failure',
  timeout: 'Task timeout', retry_exhaustion: 'Retry exhaustion',
} as const

type Settings = {
  tasks: number; tasks_per_workflow: number; topology: string; scenario: keyof typeof scenarios;
  delay_ms: number; deadline_seconds: number; confirmation?: string;
}
type Experiment = {
  id: string; status: string; created_at: string; deadline_at: string; finished_at: string | null;
  submitted_runs: number; configuration: Settings; cancel_requested: boolean;
}
type Details = Experiment & { tasks: Record<string, number> }
type Percentiles = { p50: number; p95: number; p99: number }
type Report = {
  duration_seconds: number; tasks_per_second: number | null; success_rate: number | null;
  retry_attempts: number; workflow_latency_seconds: Percentiles | null;
  queue_wait_seconds: Percentiles | null; attempt_duration_seconds: Percentiles | null;
}

export function LabWorkloadForm({ maxTasks, busy, onRun }: { maxTasks: number; busy: boolean; onRun: (settings: Settings) => void }) {
  const [settings, setSettings] = useState<Settings>({ tasks: 100, tasks_per_workflow: 50, topology: 'parallel',
    scenario: 'baseline', delay_ms: 150, deadline_seconds: 300 })
  const update = (change: Partial<Settings>) => setSettings((value) => ({ ...value, ...change }))
  const phrase = `RUN ${settings.tasks}`
  const needsConfirmation = settings.tasks >= 1000
  return <form className="panel studio-panel lab-form" onSubmit={(event) => {
    event.preventDefault()
    if (!busy && (!needsConfirmation || settings.confirmation === phrase)) onRun(settings)
  }}>
    <h2>Experiment setup</h2>
    <div className="lab-fields">
      <label>Queued tasks<select value={settings.tasks} onChange={(e) => update({ tasks: Number(e.target.value), confirmation: '' })}>
        {[100, 1000, 10000].map((n) => <option disabled={n > maxTasks} key={n} value={n}>{n.toLocaleString()}</option>)}
      </select></label>
      <label>Tasks per workflow<select value={settings.tasks_per_workflow} onChange={(e) => update({ tasks_per_workflow: Number(e.target.value) })}>
        {[20, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}
      </select></label>
      <label>Execution order<select value={settings.topology} onChange={(e) => update({ topology: e.target.value })}>
        <option value="parallel">Parallel branches</option><option value="sequential">Sequential chain</option>
      </select></label>
      <label>Scenario<select value={settings.scenario} onChange={(e) => update({ scenario: e.target.value as Settings['scenario'] })}>
        {Object.entries(scenarios).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Task delay (ms)<input type="number" min="20" max="5000" required value={settings.delay_ms} onChange={(e) => update({ delay_ms: e.target.valueAsNumber })} /></label>
      <label>Time limit (seconds)<input type="number" min="30" max="1800" required value={settings.deadline_seconds} onChange={(e) => update({ deadline_seconds: e.target.valueAsNumber })} /></label>
    </div>
    {needsConfirmation && <label className="lab-confirm">Type {phrase} to confirm
      <input value={settings.confirmation ?? ''} onChange={(e) => update({ confirmation: e.target.value })} required autoComplete="off" />
    </label>}
    <div className="lab-form-actions">
      <span>{settings.tasks / settings.tasks_per_workflow} synthetic workflows</span>
      <button className="button primary" disabled={busy || (needsConfirmation && settings.confirmation !== phrase)}>Start experiment</button>
    </div>
  </form>
}

const active = (status: string) => ['queued', 'running'].includes(status)
const seconds = (value: number | null) => value === null ? '—' : value.toFixed(2)

export function LabPage() {
  const { id } = useWorkspace()
  const client = useQueryClient()
  const [selected, setSelected] = useState('')
  const path = `/workspaces/${id}/lab`
  const key = ['workspace', id, 'lab']
  const catalog = useQuery({ queryKey: key,
    queryFn: () => request<{ max_tasks: number; items: Experiment[] }>(path), retry: false,
    refetchInterval: (query) => query.state.data?.items.some((item) => active(item.status)) ? 2000 : false })
  const current = catalog.data?.items.find((item) => item.id === selected) ?? catalog.data?.items[0]
  const details = useQuery({ queryKey: [...key, current?.id], enabled: Boolean(current),
    queryFn: () => request<Details>(`${path}/${current?.id}`),
    refetchInterval: (query) => query.state.data && active(query.state.data.status) ? 1500 : false })
  const report = useQuery({ queryKey: [...key, current?.id, 'report'], enabled: Boolean(details.data && !active(details.data.status)),
    queryFn: () => request<Report>(`${path}/${current?.id}/report`) })
  const run = useMutation({ mutationFn: (settings: Settings) => write<Experiment>(path, 'POST', settings),
    onSuccess: (item) => { setSelected(item.id); void client.invalidateQueries({ queryKey: key }) } })
  const cancel = useMutation({ mutationFn: (experiment: string) => write(`${path}/${experiment}/cancel`, 'POST'),
    onSuccess: () => void client.invalidateQueries({ queryKey: key }) })
  const item = details.data ?? current
  const tasks = details.data?.tasks ?? {}
  const final = ['succeeded', 'failed', 'skipped', 'cancelled'].reduce((sum, state) => sum + (tasks[state] ?? 0), 0)
  const error = run.error ?? cancel.error ?? details.error ?? report.error

  return <section className="studio-page">
    <header className="page-header"><div><h1>Distributed systems lab</h1><p>Run synthetic workflows on the isolated lab stack.</p></div>
      <FlaskConical aria-hidden size={26} /></header>
    {catalog.isPending && <Loading label="Loading lab experiments" />}
    {catalog.error && <ErrorPanel error={catalog.error} retry={() => { void catalog.refetch() }} />}
    {catalog.data && <>
      {error && <Alert error={error} />}
      <div className="lab-layout">
        <LabWorkloadForm maxTasks={catalog.data.max_tasks} busy={run.isPending || catalog.data.items.some((row) => active(row.status))} onRun={run.mutate} />
        <section className="panel studio-panel" aria-label="Experiment results">
          <h2>Experiment results</h2>
          {item ? <>
            <label>Experiment<select value={item.id} onChange={(event) => setSelected(event.target.value)}>
              {catalog.data.items.map((entry) => <option key={entry.id} value={entry.id}>{formatDateTime(entry.created_at)} · {scenarios[entry.configuration.scenario]} · {entry.configuration.tasks.toLocaleString()} tasks</option>)}
            </select></label>
            <p role="status" className="lab-status">{item.cancel_requested && active(item.status) ? 'Cancelling' : item.status} · {final.toLocaleString()} of {item.configuration.tasks.toLocaleString()} tasks finished</p>
            <progress aria-label="Finished tasks" max={item.configuration.tasks} value={final} />
            <p className="muted">{tasks.ready ?? 0} ready · {tasks.running ?? 0} running · {tasks.failed ?? 0} failed</p>
            {active(item.status) && <button className="button secondary" onClick={() => cancel.mutate(item.id)} disabled={item.cancel_requested || cancel.isPending}>Cancel experiment</button>}
            {report.data && <>
              <p>{seconds(report.data.tasks_per_second)} successful tasks/s · {report.data.retry_attempts} retries</p>
              <div className="table-scroll"><table className="lab-table"><thead><tr><th>Latency (s)</th><th>p50</th><th>p95</th><th>p99</th></tr></thead><tbody>
                {([['Workflow completion', report.data.workflow_latency_seconds], ['Queue wait', report.data.queue_wait_seconds],
                  ['Task attempt', report.data.attempt_duration_seconds]] as const).map(([label, data]) => <tr key={label}><th scope="row">{label}</th><td>{seconds(data?.p50 ?? null)}</td><td>{seconds(data?.p95 ?? null)}</td><td>{seconds(data?.p99 ?? null)}</td></tr>)}
              </tbody></table></div>
            </>}
          </> : <p className="muted">Start an experiment to see task progress and measured latency.</p>}
        </section>
      </div>
      <p className="muted">Use the host-side lab runner to change the worker count, terminate a worker, or restart the scheduler.</p>
    </>}
  </section>
}
