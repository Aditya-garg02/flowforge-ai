import { ApiError, request, write } from '../api'
import type { Workflow } from '../api'
import type { Json, JsonObject } from '../execution-api'
import type { Graph, Issue, NodeKind, NodeSpec } from './model'

export type Draft = { graph: Graph; revision: number }
export type FileEntry = { id: string; name: string; size: number; created_at?: string }
export type Trigger = {
  id: string; node_id: string; kind: 'webhook' | 'schedule'; enabled: boolean; version: number;
  interval_seconds: number | null; next_fire_at: string | null; last_fire_at: string | null; token?: string | null;
  options: ScheduleOptions | WebhookOptions | null;
}
export type ScheduleOptions = { cron: string; timezone: string; start_date: string | null; end_date: string | null;
  missed: 'skip' | 'coalesce' | 'catch_up'; overlap: 'allow' | 'skip' }
export type WebhookOptions = { method: string; input_mapping: JsonObject; id_field: string; status_field: string; rate_limit: number; github_signing?: string }
export type TriggerReceipt = { id: string; created_at: string; scheduled_at: string | null; outcome: string; method: string | null;
  execution_id: string | null; status: string | null }
const path = (workspace: string, id: string) => `/workspaces/${workspace}/workflows/${encodeURIComponent(id)}`
const filePath = (workspace: string) => `/workspaces/${workspace}/files`
export const fileUrl = (workspace: string, id: string) => `/api/v1${filePath(workspace)}/${encodeURIComponent(id)}`

export const builderApi = {
  nodes: (signal?: AbortSignal) => request<NodeKind[]>('/node-types', { signal }),
  draft: (workspace: string, id: string, signal?: AbortSignal) => request<Draft>(`${path(workspace, id)}/draft`, { signal }),
  save: (workspace: string, id: string, draft: Draft) => write<Draft>(`${path(workspace, id)}/draft`, 'PATCH', draft),
  duplicate: (workspace: string, id: string) => write<Workflow>(`${path(workspace, id)}/duplicate`, 'POST'),
  validate: (workspace: string, id: string, graph: Graph) => write<{ valid: boolean; issues: Issue[] }>(`${path(workspace, id)}/validate`, 'POST', graph),
  export: (workspace: string, id: string, graph: Graph) => write<Graph>(`${path(workspace, id)}/export`, 'POST', graph),
  test: (workspace: string, id: string, node: NodeSpec, values: Json[], inputs: JsonObject) =>
    write<{ output: JsonObject; input_values: Json[]; logs: { level: string; message: string }[] }>(
      `${path(workspace, id)}/test-node`, 'POST', { node, values, inputs },
    ),
  files: (workspace: string, signal?: AbortSignal) => request<FileEntry[]>(filePath(workspace), { signal }),
  triggers: (workspace: string, id: string, signal?: AbortSignal) => request<Trigger[]>(`${path(workspace, id)}/triggers`, { signal }),
  deploy: (workspace: string, id: string, version: number, node: string, inputs: JsonObject, options?: { schedule?: ScheduleOptions; webhook?: WebhookOptions }) =>
    write<Trigger>(`${path(workspace, id)}/triggers`, 'POST', { version, node_id: node, inputs, ...options }),
  disableTrigger: (workspace: string, id: string, trigger: string) => write<void>(`${path(workspace, id)}/triggers/${trigger}`, 'DELETE'),
  enableSchedule: (workspace: string, id: string, trigger: string) => write<Trigger>(`${path(workspace, id)}/triggers/${trigger}`, 'PATCH', { enabled: true }),
  previewSchedule: (workspace: string, id: string, schedule: ScheduleOptions) =>
    write<{ next: string[] }>(`${path(workspace, id)}/triggers/preview`, 'POST', schedule),
  triggerHistory: (workspace: string, id: string, trigger: string, offset: number, signal?: AbortSignal) =>
    request<TriggerReceipt[]>(`${path(workspace, id)}/triggers/${trigger}/history?offset=${offset}`, { signal }),
  upload: async (workspace: string, file: File) => {
    if (file.size > 5 * 1024 * 1024) throw new Error('Files are limited to 5 MiB.')
    const response = await fetch(`/api/v1${filePath(workspace)}?name=${encodeURIComponent(file.name)}`, {
      method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/octet-stream', 'X-FlowForge-Request': '1' }, body: file,
    })
    if (!response.ok) {
      const data = await response.json().catch(() => null)
      throw new ApiError(data?.error?.message ?? 'The upload failed.', response.status, data?.error?.code)
    }
    return response.json() as Promise<FileEntry>
  },
}
