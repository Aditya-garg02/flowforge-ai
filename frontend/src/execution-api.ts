import { request, write } from './api'

export type Json = null | string | number | boolean | Json[] | { [key: string]: Json }
export type JsonObject = { [key: string]: Json }
export type VersionSummary = { id: string; number: number; created_at: string }
export type Version = VersionSummary & { definition: JsonObject }
export type RunStatus = 'pending' | 'running' | 'paused' | 'succeeded' | 'failed' | 'cancelled'
export type TaskStatus = Exclude<RunStatus, 'paused'> | 'ready' | 'skipped' | 'retrying'
type Problem = { code: string; message: string }

export type RunSummary = {
  id: string
  workflow_id: string
  version: number
  status: RunStatus
  created_at: string
  started_at: string | null
  finished_at: string | null
  cancel_requested_at: string | null
  error: Problem | null
}

export type TaskSummary = {
  node_id: string
  status: TaskStatus
  attempt: number
  started_at: string | null
  finished_at: string | null
  error: Problem | null
  retry_due_at: string | null
}

export type Run = RunSummary & { input_data: JsonObject; output_data: JsonObject | null; tasks: TaskSummary[] }
export type Task = TaskSummary & {
  input_values: Json[] | null
  output_data: JsonObject | null
  logs: { id: string; created_at: string; attempt: number; level: string; event: string; message: string }[]
  dispatches: { id: string; attempt: number; publish_count: number; queue: string; worker_name: string | null;
    claimed_at: string | null; lease_expires_at: string | null; outcome: string | null; dead_lettered_at: string | null; error: Problem | null }[]
}

export type WorkspaceRun = RunSummary & { workflow_name: string }
export type Workers = { can_manage: boolean; workers: { id: string; name: string; status: 'online' | 'draining' | 'offline';
  queues: string[]; concurrency: number; last_seen_at: string; drain_requested: boolean; active_here: number }[] }
export type Queues = { counts: { queue: string; waiting: number; running: number; retrying: number; dead_letters: number }[];
  entries: { id: string; execution_id: string; node_id: string; queue: string; priority: number; status: string;
    attempt: number; available_at: string | null; publish_count: number; worker_name: string | null; error: Problem | null }[] }

const workflow = (workspace: string, id: string) => `/workspaces/${workspace}/workflows/${id}`
const run = (workspace: string, id: string) => `/workspaces/${workspace}/executions/${encodeURIComponent(id)}`

export const executionApi = {
  versions: (ws: string, id: string, offset: number, signal?: AbortSignal) =>
    request<VersionSummary[]>(`${workflow(ws, id)}/versions?limit=50&offset=${offset}`, { signal }),
  version: (ws: string, id: string, version: number, signal?: AbortSignal) =>
    request<Version>(`${workflow(ws, id)}/versions/${version}`, { signal }),
  publish: (ws: string, id: string, definition: JsonObject) => write<Version>(`${workflow(ws, id)}/versions`, 'POST', definition),
  history: (ws: string, id: string, offset: number, signal?: AbortSignal) =>
    request<RunSummary[]>(`${workflow(ws, id)}/executions?limit=10&offset=${offset}`, { signal }),
  start: (ws: string, id: string, version: number, inputs: JsonObject, key: string) =>
    write<RunSummary>(`${workflow(ws, id)}/executions`, 'POST', { version, inputs }, { 'Idempotency-Key': key }),
  inspect: (ws: string, id: string, signal?: AbortSignal) => request<Run>(run(ws, id), { signal }),
  cancel: (ws: string, id: string) => write<RunSummary>(`${run(ws, id)}/cancel`, 'POST'),
  changeRun: (ws: string, id: string, action: 'pause' | 'resume' | 'retry', node?: string) =>
    write<RunSummary>(`${run(ws, id)}${node ? `/tasks/${encodeURIComponent(node)}` : ''}/${action}`, 'POST'),
  task: (ws: string, id: string, node: string, signal?: AbortSignal) =>
    request<Task>(`${run(ws, id)}/tasks/${encodeURIComponent(node)}`, { signal }),
  workspaceHistory: (ws: string, status: RunStatus | '', offset: number, signal?: AbortSignal) =>
    request<WorkspaceRun[]>(`/workspaces/${ws}/executions?limit=20&offset=${offset}${status ? `&status=${status}` : ''}`, { signal }),
  workers: (ws: string, signal?: AbortSignal) => request<Workers>(`/workspaces/${ws}/workers`, { signal }),
  updateWorker: (ws: string, id: string, drain: boolean) => write<void>(`/workspaces/${ws}/workers/${id}`, 'PATCH', { drain }),
  queues: (ws: string, view: 'active' | 'dead', signal?: AbortSignal) => request<Queues>(`/workspaces/${ws}/queues?view=${view}`, { signal }),
}

export const active = (status: RunStatus) => status === 'pending' || status === 'running' || status === 'paused'
