import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, ErrorPanel, formatDateTime, Loading } from './components'
import { executionApi } from './execution-api'
import type { RunStatus } from './execution-api'
import { Status } from './executions'
import { useWorkspace } from './shell'
import { workspaceKey } from './state'

export function WorkersPage() {
  const workspace = useWorkspace()
  const queryClient = useQueryClient()
  const key = [...workspaceKey(workspace.id), 'workers']
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => executionApi.workers(workspace.id, signal), refetchInterval: 2500 })
  const change = useMutation({ mutationFn: ({ id, drain }: { id: string; drain: boolean }) => executionApi.updateWorker(workspace.id, id, drain),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: key }) })
  return <>
    <header className="page-header"><div><h1>Workers</h1><p>Worker availability, queue capabilities and assignments in this workspace.</p></div></header>
    {query.isPending && <Loading label="Loading workers" />}
    {query.isError && <ErrorPanel error={query.error} retry={() => void query.refetch()} />}
    {change.error && <Alert error={change.error} />}
    {query.data && <section className="panel table-scroll operations-table" aria-label="Worker roster">
      {query.data.workers.length === 0 ? <div className="empty"><h2>No workers have registered</h2></div> : <table>
        <thead><tr><th scope="col">Worker</th><th scope="col">Availability</th><th scope="col">Queues</th><th scope="col">Slots</th><th scope="col">Active here</th><th scope="col">Heartbeat</th>{query.data.can_manage && <th scope="col">Assignments</th>}</tr></thead>
        <tbody>{query.data.workers.map((worker) => <tr key={worker.id}>
          <th scope="row"><strong>{worker.name}</strong><small className="ops-subtitle">{worker.id.slice(0, 8)}</small></th>
          <td><span className={`badge run-status status-${worker.status}`}><span aria-hidden />{worker.status}</span></td>
          <td>{worker.queues.join(', ')}</td><td>{worker.concurrency}</td><td>{worker.active_here}</td><td>{formatDateTime(worker.last_seen_at)}</td>
          {query.data.can_manage && <td>{worker.status !== 'offline' && <button className="button secondary" disabled={change.isPending}
            onClick={() => change.mutate({ id: worker.id, drain: !worker.drain_requested })}>{worker.drain_requested ? 'Accept assignments' : 'Drain worker'}</button>}</td>}
        </tr>)}</tbody>
      </table>}
    </section>}
  </>
}

export function QueuesPage() {
  const workspace = useWorkspace()
  const [view, setView] = useState<'active' | 'dead'>('active')
  const query = useQuery({ queryKey: [...workspaceKey(workspace.id), 'queues', view],
    queryFn: ({ signal }) => executionApi.queues(workspace.id, view, signal), refetchInterval: 2500 })
  return <>
    <header className="page-header"><div><h1>Task queues</h1><p>Dispatch state and dead letters recorded in PostgreSQL for this workspace.</p></div></header>
    <div className="execution-actions ops-filters">
      <button className={`button ${view === 'active' ? 'primary' : 'secondary'}`} aria-pressed={view === 'active'} onClick={() => setView('active')}>Active</button>
      <button className={`button ${view === 'dead' ? 'primary' : 'secondary'}`} aria-pressed={view === 'dead'} onClick={() => setView('dead')}>Dead letters</button>
    </div>
    {query.isPending && <Loading label="Loading task queues" />}
    {query.isError && <ErrorPanel error={query.error} retry={() => void query.refetch()} />}
    {query.data && <>
      <div className="queue-cards">{query.data.counts.map((item) => <section className="panel execution-panel" key={item.queue}>
        <h2>{item.queue === 'http' ? 'HTTP' : 'Compute'}</h2><dl>
          {([['Waiting', item.waiting], ['Running', item.running], ['Retrying', item.retrying], ['Dead letters', item.dead_letters]] as const)
            .map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}
        </dl>
      </section>)}</div>
      <section className="panel table-scroll operations-table" aria-label={view === 'dead' ? 'Dead letter entries' : 'Active queue entries'}>
        {query.data.entries.length === 0 ? <div className="empty"><h2>{view === 'dead' ? 'No dead letters' : 'No active queue entries'}</h2></div> : <table>
          <thead><tr><th scope="col">Task</th><th scope="col">Queue</th><th scope="col">Priority</th><th scope="col">State</th><th scope="col">Attempt</th><th scope="col">Published</th><th scope="col">Worker</th></tr></thead>
          <tbody>{query.data.entries.map((entry) => <tr key={entry.id}>
            <th scope="row"><Link className="back-link ops-link" to={`/executions/${entry.execution_id}`}>{entry.node_id}</Link>
              {entry.error && <small className="ops-subtitle">{entry.error.message}</small>}</th>
            <td>{entry.queue}</td><td>{entry.priority}</td><td><span className="badge run-status">{entry.status}</span>
              {entry.available_at && <small className="ops-subtitle">{formatDateTime(entry.available_at)}</small>}</td>
            <td>{entry.attempt}</td><td>{entry.publish_count}</td><td>{entry.worker_name ?? 'Awaiting assignment'}</td>
          </tr>)}</tbody>
        </table>}
      </section>
    </>}
  </>
}

const statuses: RunStatus[] = ['pending', 'running', 'paused', 'succeeded', 'failed', 'cancelled']

export function ExecutionHistoryPage() {
  const workspace = useWorkspace()
  const [status, setStatus] = useState<RunStatus | ''>('')
  const [offset, setOffset] = useState(0)
  const query = useQuery({ queryKey: [...workspaceKey(workspace.id), 'history', status, offset],
    queryFn: ({ signal }) => executionApi.workspaceHistory(workspace.id, status, offset, signal), refetchInterval: 3000 })
  return <>
    <header className="page-header"><div><h1>Execution history</h1><p>Published workflow runs in your workspace.</p></div></header>
    <div className="execution-actions ops-filters"><label>Status <select value={status} onChange={(event) => { setStatus(event.target.value as RunStatus | ''); setOffset(0) }}>
      <option value="">All states</option>{statuses.map((item) => <option key={item}>{item}</option>)}
    </select></label></div>
    {query.isPending && <Loading label="Loading history" />}
    {query.isError && <ErrorPanel error={query.error} retry={() => void query.refetch()} />}
    {query.data && <section className="panel table-scroll operations-table" aria-label="Execution records">
      {query.data.length === 0 ? <div className="empty"><h2>No executions on this page</h2></div> : <table>
        <thead><tr><th scope="col">Workflow</th><th scope="col">Version</th><th scope="col">Status</th><th scope="col">Created</th><th scope="col">Finished</th></tr></thead>
        <tbody>{query.data.map((run) => <tr key={run.id}>
          <th scope="row"><Link className="back-link ops-link" to={`/executions/${run.id}`}>{run.workflow_name}</Link><small className="ops-subtitle">{run.id.slice(0, 8)}</small></th>
          <td>{run.version}</td><td><Status status={run.status} /></td><td>{formatDateTime(run.created_at)}</td><td>{run.finished_at ? formatDateTime(run.finished_at) : '—'}</td>
        </tr>)}</tbody>
      </table>}
      {(offset > 0 || query.data.length === 20) && <div className="execution-actions ops-filters">
        <button className="button secondary" disabled={offset === 0} onClick={() => setOffset(offset - 20)}>Previous</button>
        <button className="button secondary" disabled={query.data.length < 20} onClick={() => setOffset(offset + 20)}>Next</button>
      </div>}
    </section>}
  </>
}
