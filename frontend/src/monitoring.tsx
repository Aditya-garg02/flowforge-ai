import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { request } from './api'
import { formatDateTime } from './components'
import type { Run } from './execution-api'

type Span = {
  id: string; node_id: string; attempt: number; worker_name: string | null; queue: string;
  claimed_at: string | null; closed_at: string | null; outcome: string | null
}
type Log = { id: string; node_id: string; created_at: string; attempt: number; level: string; event: string; message: string }
type Snapshot = { run: Run; attempts: Span[]; retries: Record<string, number>; logs: Log[]; server_time: string }
type Frame = Partial<Snapshot> & Pick<Snapshot, 'server_time'> & { sequence: number }
export const runKey = (workspace: string, id: string) => ['workspace', workspace, 'execution', id]

export function useExecutionStream(workspace: string, id?: string) {
  const cache = useQueryClient()
  const [latest, setLatest] = useState<Snapshot>()
  const [online, setOnline] = useState(false)
  useEffect(() => {
    if (!id) return
    const path = `/workspaces/${workspace}/executions/${id}`
    const key = runKey(workspace, id)
    let socket: WebSocket | undefined
    let disposed = false
    let timer: number | undefined
    let watchdog: number | undefined
    let failures = 0
    let sequence = 0
    const abort = new AbortController()
    function apply(frame: Frame) {
      if (disposed || sequence >= frame.sequence) return
      sequence = frame.sequence
      if (frame.run) {
        cache.setQueryData(key, frame.run)
        setLatest(frame as Snapshot)
        void cache.invalidateQueries({ queryKey: [...key, 'task'], refetchType: 'active' })
      } else setLatest((prior) => prior && prior.run.id === id ? { ...prior, server_time: frame.server_time } : prior)
    }
    async function resync() {
      try {
        const point = sequence
        const state = await request<Snapshot>(`${path}/monitor`, { signal: abort.signal })
        if (!disposed && point === sequence) {
          cache.setQueryData(key, state.run)
          setLatest(state)
        }
      } catch { /* The execution REST query displays access and transport errors. */ }
    }
    function connect() {
      if (disposed) return
      sequence = 0
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const connection = new WebSocket(`${protocol}//${location.host}/api/v1${path}/stream`)
      socket = connection
      function deadline() {
        window.clearTimeout(watchdog)
        watchdog = window.setTimeout(() => connection.close(), 7500)
      }
      deadline()
      connection.onmessage = (event) => {
        const frame = JSON.parse(event.data) as Frame
        if (!Number.isInteger(frame.sequence)) return
        failures = 0
        setOnline(true)
        deadline()
        apply(frame)
      }
      connection.onclose = () => {
        if (disposed) return
        window.clearTimeout(watchdog)
        setOnline(false)
        void resync()
        timer = window.setTimeout(connect, Math.min(10000, 750 * 2 ** Math.min(failures++, 4)))
      }
    }
    void resync()
    connect()
    return () => {
      disposed = true
      abort.abort()
      window.clearTimeout(timer)
      window.clearTimeout(watchdog)
      if (socket) {
        socket.onclose = null
        socket.onmessage = null
        if (socket.readyState === WebSocket.CONNECTING) socket.onopen = () => socket?.close()
        else socket.close()
      }
    }
  }, [workspace, id, cache])
  return { online: online && latest?.run.id === id, snapshot: latest?.run.id === id ? latest : undefined }
}

const dateMillis = (value: string) => new Date(value).getTime()
const isoSeconds = (time: number) => `${(time / 1000).toFixed(1)} s`
const terminal = new Set(['succeeded', 'failed', 'cancelled', 'skipped'])

export function Timeline({ run, snapshot, online, select }: {
  run: Run; snapshot?: Snapshot; online: boolean; select: (node: string) => void
}) {
  const from = dateMillis(run.started_at ?? run.created_at)
  const until = dateMillis(run.finished_at ?? snapshot?.server_time ?? run.created_at)
  const elapsed = Math.max(0, until - from)
  const spanLength = Math.max(1000, elapsed)
  const finished = run.tasks.filter((item) => terminal.has(item.status)).length
  const actual = snapshot?.attempts.filter((item) => item.claimed_at) ?? []
  const attempts = actual.length ? actual : run.tasks.flatMap((task) => task.started_at ? [{
    id: task.node_id, node_id: task.node_id, attempt: task.attempt, worker_name: null, queue: '',
    claimed_at: task.started_at, closed_at: task.finished_at, outcome: task.status,
  }] : [])
  const rows = [...attempts].sort((a, b) => (a.claimed_at ?? '').localeCompare(b.claimed_at ?? ''))
  return <section className="panel execution-panel timeline" aria-label="Execution monitoring">
    <div className="panel-header"><div><h2>Execution timeline</h2><p>Overlapping bars show attempts running in parallel.</p></div>
      <span className={online ? 'status-online' : 'muted'}>{online ? 'Live updates' : 'REST updates'}</span></div>
    <div className="timeline-progress"><progress aria-label="Execution progress" value={finished} max={Math.max(1, run.tasks.length)} />
      <span>{finished} / {run.tasks.length} tasks · {isoSeconds(elapsed)}</span></div>
    {!rows.length && <p className="muted">No task attempts have started.</p>}
    {rows.length > 0 && <div className="timeline-chart">
      <div className="timeline-scale"><span>Start</span><span>{isoSeconds(spanLength / 2)}</span><span>{isoSeconds(spanLength)}</span></div>
      {rows.map((item) => {
        const start = dateMillis(item.claimed_at!)
        const end = item.closed_at ? dateMillis(item.closed_at) : until
        const left = Math.min(99, Math.max(0, (start - from) / spanLength * 100))
        const width = Math.max(1, Math.min(100 - left, (end - start) / spanLength * 100))
        const description = `${isoSeconds(Math.max(0, end - start))} · ${formatDateTime(item.claimed_at!)}${item.closed_at ? ` → ${formatDateTime(item.closed_at)}` : ''}`
        return <div className="timeline-row" key={item.id}>
          <button onClick={() => select(item.node_id)}>{item.node_id} · #{item.attempt}</button>
          <div className="timeline-track" aria-label={description} title={description}>
            <span className={`status-${item.outcome ?? 'running'}`} style={{ left: `${left}%`, width: `${width}%` }} />
          </div><small>{item.worker_name ?? 'Unassigned'} · {isoSeconds(Math.max(0, end - start))}</small>
        </div>
      })}
    </div>}
    <details className="timeline-logs"><summary>Live structured logs</summary>
      {snapshot?.logs.length ? <ul className="node-logs">{snapshot.logs.map((log) => <li key={log.id}>
        <small>{formatDateTime(log.created_at)} · {log.node_id} · #{log.attempt} · {log.level} · {log.event}</small><p>{log.message}</p>
      </li>)}</ul> : <p className="muted">No execution logs yet.</p>}
    </details>
  </section>
}
