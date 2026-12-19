import { useQuery } from '@tanstack/react-query'
import { Activity, ArrowUpRight, CalendarDays, CirclePlus, Pencil, Plus, Trash2, Workflow } from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { useState } from 'react'
import { api, request } from './api'
import type { ActivityDay, WorkflowEvent } from './api'
import { ErrorPanel, formatDateTime, Loading } from './components'
import { canEdit, useWorkspace } from './shell'
import { workspaceKey } from './state'

const labelDate = (date: string) => new Intl.DateTimeFormat(undefined, {
  month: 'short', day: 'numeric', timeZone: 'UTC',
}).format(new Date(date))

const eventIcons = { 'workflow.created': CirclePlus, 'workflow.updated': Pencil, 'workflow.deleted': Trash2 }
const eventLabels = { 'workflow.created': 'Created', 'workflow.updated': 'Updated', 'workflow.deleted': 'Deleted' }
const series = [
  { key: 'created', label: 'Created', color: 'var(--chart-trend)' },
  { key: 'updated', label: 'Updated', color: 'var(--chart-info)' },
  { key: 'deleted', label: 'Deleted', color: 'var(--chart-failure)' },
] as const

type Analytics = {
  total_workflows: number; active_workflows: number; success_rate: number | null; failed_executions: number;
  duration: { average: number | null; p50: number | null; p95: number | null };
  running_tasks: number; queued_tasks: number; active_workers: number; retries: number; retry_frequency: number | null;
  trend: { date: string; succeeded: number; failed: number; cancelled: number; started: number }[];
  recent: { id: string; name: string; status: string; created_at: string }[];
}
const rate = (value: number | null) => value === null ? '—' : `${(value * 100).toFixed(1)}%`
const duration = (value: number | null) => value === null ? '—' : `${value.toFixed(1)} s`
const executionSeries = [
  { key: 'succeeded', label: 'Succeeded', color: 'var(--chart-success)' },
  { key: 'failed', label: 'Failed', color: 'var(--chart-failure)' },
  { key: 'cancelled', label: 'Cancelled', color: 'var(--chart-caution)' },
] as const

export default function DashboardPage() {
  const workspace = useWorkspace()
  const [days, setDays] = useState(7)
  const [end, setEnd] = useState('')
  const metrics = useQuery({
    queryKey: [...workspaceKey(workspace.id), 'analytics', days, end],
    queryFn: ({ signal }) => request<Analytics>(`/workspaces/${workspace.id}/analytics?days=${days}${end ? `&end=${end}` : ''}`, { signal }),
    refetchInterval: 12000,
  })
  const dashboard = useQuery({
    queryKey: [...workspaceKey(workspace.id), 'dashboard'],
    queryFn: ({ signal }) => api.dashboard(workspace.id, signal),
  })
  if (dashboard.isPending) return <Loading label="Loading dashboard" />
  if (dashboard.isError) return <ErrorPanel error={dashboard.error} retry={() => void dashboard.refetch()} />
  const data = dashboard.data
  const cards = [
    { label: 'Workflows', total: data.total_workflows, description: 'Current drafts', icon: Workflow, accent: 'violet' },
    { label: 'Created', total: data.created_last_7_days, description: 'Last 7 days', icon: CirclePlus, accent: 'blue' },
    { label: 'Updates', total: data.updated_last_7_days, description: 'Last 7 days', icon: Pencil, accent: 'mint' },
  ] as const
  return (
    <>
      <header className="page-header">
        <div><h1>Overview</h1><p>Workflow activity and execution performance.</p></div>
        {canEdit(workspace) && <Link className="button primary" to="/workflows?new=1"><Plus size={17} aria-hidden /> New workflow</Link>}
      </header>
      <div className="dashboard-filter">
        <label>Time window <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
          <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
        </select></label>
        <label>Through date (UTC) <input aria-label="Through date (UTC)" type="date" value={end} onChange={(event) => setEnd(event.target.value)} /></label>
      </div>
      {metrics.isError && <ErrorPanel error={metrics.error} retry={() => void metrics.refetch()} />}
      {metrics.isPending && <Loading label="Loading execution metrics" />}
      {metrics.data && <Operational data={metrics.data} />}
      <div className="stat-grid">
        {cards.map(({ label, total, description, icon: Icon, accent }) => <article className="panel stat" key={label}>
          <div className="stat-label"><h2>{label}</h2><span className={`stat-icon ${accent}`}><Icon size={17} aria-hidden /></span></div>
          <p className="stat-value">{total.toLocaleString()}</p><p className="muted stat-description">{description}</p>
        </article>)}
      </div>
      <div className="dashboard-grid">
        <section className="panel chart-panel" aria-labelledby="activity-title">
          <div className="panel-header"><div><h2 id="activity-title">Workflow activity</h2><p>Draft changes by day</p></div>
            <span className="period"><CalendarDays size={15} aria-hidden /> 7 days · UTC</span>
          </div>
          <ActivityChart data={data.activity} />
        </section>
        <section className="panel event-panel" aria-labelledby="recent-title">
          <div className="panel-header"><div><h2 id="recent-title">Recent activity</h2><p>Latest workspace changes</p></div>
            <Link className="icon-button" to="/workflows" aria-label="View workflows" title="View workflows"><ArrowUpRight size={20} aria-hidden /></Link>
          </div>
          {data.recent_events.length ? <ul className="events">
            {data.recent_events.map((event) => <Event key={event.id} event={event} />)}
          </ul> : <div className="event-empty"><span className="empty-icon"><Activity size={22} aria-hidden /></span>
            <h3>No activity yet</h3><p>Changes appear here when you start working on a workflow.</p></div>}
        </section>
      </div>
    </>
  )
}

function Event({ event }: { event: WorkflowEvent }) {
  const Icon = eventIcons[event.action]
  return <li className="event-row">
    <span className="event-icon"><Icon size={16} aria-hidden /></span>
    <div className="event-text"><strong>{event.resource_name}</strong>
      <p>{eventLabels[event.action]} <span aria-hidden>·</span> <time dateTime={event.created_at}>{formatDateTime(event.created_at)}</time></p>
    </div>
  </li>
}

function ActivityChart({ data }: { data: ActivityDay[] }) {
  return <MetricsChart data={data} lines={series} description="Workflow changes by UTC day" />
}

function Operational({ data }: { data: Analytics }) {
  const cards = [
    ['Total workflows', data.total_workflows, 'Current workspace'],
    ['Active workflows', data.active_workflows, 'Published workflows'],
    ['Success rate', rate(data.success_rate), 'Succeeded ÷ succeeded and failed'],
    ['Failed executions', data.failed_executions, 'Selected window'],
    ['Average duration', duration(data.duration.average), `Median ${duration(data.duration.p50)} · p95 ${duration(data.duration.p95)}`],
    ['Running tasks', data.running_tasks, 'Current state'],
    ['Queued tasks', data.queued_tasks, 'Ready or waiting to retry'],
    ['Active workers', data.active_workers, 'Available in this deployment'],
    ['Retry frequency', rate(data.retry_frequency), `${data.retries} retry attempts in the selected window`],
  ]
  return <>
    <div className="stat-grid">{cards.map(([label, value, hint]) => <article className="panel stat" key={label}>
      <h2>{label}</h2><p className="stat-value">{typeof value === 'number' ? value.toLocaleString() : value}</p>
      <p className="muted stat-description">{hint}</p></article>)}</div>
    <div className="dashboard-grid operation-trends">
      <section className="panel chart-panel"><div className="panel-header"><div><h2>Execution trends</h2><p>Outcomes by submission date in UTC</p></div></div>
        {data.trend.some((item) => item.started) ? <MetricsChart data={data.trend} lines={executionSeries} description="Execution outcomes by UTC day" />
          : <div className="event-empty"><h3>No executions in this window</h3><p>Run a workflow or choose another date range.</p></div>}
      </section>
      <section className="panel event-panel"><div className="panel-header"><h2>Recent executions</h2></div>
        {data.recent.length ? <ul className="events">{data.recent.map((run) => <li className="event-row" key={run.id}>
          <div className="event-text"><Link to={`/executions/${run.id}`}>{run.name}</Link>
            <p><span className={`status-${run.status}`}>{run.status}</span> · {formatDateTime(run.created_at)}</p></div>
        </li>)}</ul> : <div className="event-empty"><p>Executions will appear here after they start.</p></div>}
      </section>
    </div></>
}

function MetricsChart({ data, lines, description }: { data: { date: string }[]; lines: readonly { key: string; label: string; color: string }[]; description: string }) {
  return <>
    <ul className="chart-legend">{lines.map(({ label, color }) => <li key={label}><span style={{ background: color }} />{label}</li>)}</ul>
    <div className="chart" role="region" aria-label={description}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <AreaChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -18 }} accessibilityLayer>
          <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 4" />
          <XAxis dataKey="date" tickFormatter={labelDate} tickLine={false} axisLine={false} minTickGap={18} tickMargin={11} tick={{ fill: 'var(--muted)', fontSize: 11 }} />
          <YAxis allowDecimals={false} domain={[0, (maximum: number) => Math.max(2, maximum)]} tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }} />
          <Tooltip labelFormatter={(date) => labelDate(String(date))} cursor={{ stroke: 'var(--muted)' }}
            contentStyle={{ background: 'var(--surface-raised)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 13 }} />
          {lines.map(({ key, color, label }) => <Area key={key} dataKey={key} name={label} type="linear"
            stroke={color} fill={color} fillOpacity={0.07} strokeWidth={2} isAnimationActive={false} />)}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  </>
}
