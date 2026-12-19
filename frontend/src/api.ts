export type Role = 'owner' | 'admin' | 'editor' | 'operator' | 'viewer'
export type Workspace = { id: string; name: string; role: Role; kind: 'personal' | 'team' }
export type Identity = {
  user: { id: string; email: string; display_name: string }
  workspaces: Workspace[]
}
export type Workflow = {
  id: string
  workspace_id: string
  name: string
  description: string
  created_at: string
  updated_at: string
}
export type WorkflowPage = { items: Workflow[]; total: number; limit: number; offset: number }
export type WorkflowInput = Pick<Workflow, 'name' | 'description'>
export type ActivityDay = { date: string; created: number; updated: number; deleted: number }
export type WorkflowEvent = {
  id: string
  action: 'workflow.created' | 'workflow.updated' | 'workflow.deleted'
  resource_id: string
  resource_name: string
  created_at: string
}
export type Dashboard = {
  total_workflows: number
  created_last_7_days: number
  updated_last_7_days: number
  activity: ActivityDay[]
  recent_events: WorkflowEvent[]
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
    public requestId?: string,
    public fields: { path: (string | number)[]; message: string }[] = [],
  ) {
    super(message)
  }
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers = new Headers(options.headers)
  headers.set('Accept', 'application/json')
  if (method !== 'GET') headers.set('X-FlowForge-Request', '1')
  if (options.body) headers.set('Content-Type', 'application/json')
  const response = await fetch(`/api/v1${path}`, { ...options, headers, credentials: 'same-origin' })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new ApiError(
      body?.error?.message ?? 'FlowForge AI could not reach the API. Try again shortly.',
      response.status,
      body?.error?.code,
      body?.error?.request_id ?? response.headers.get('X-Request-ID'),
      body?.error?.fields,
    )
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export function write<T>(path: string, method: 'POST' | 'PATCH' | 'DELETE', body?: object, headers?: HeadersInit) {
  return request<T>(path, { method, body: body ? JSON.stringify(body) : undefined, headers })
}

const workspacePath = (id: string) => `/workspaces/${id}`
const workflowPath = (workspace: string, id = '') =>
  `${workspacePath(workspace)}/workflows${id ? `/${encodeURIComponent(id)}` : ''}`

export const api = {
  registration: (signal?: AbortSignal) => request<{ enabled: boolean }>('/auth/registration', { signal }),
  identity: (signal?: AbortSignal) => request<Identity>('/auth/me', { signal }).catch((error) => {
    if (error instanceof ApiError && error.status === 401) return null
    throw error
  }),
  signIn: (fields: { email: string; password: string }) => write<Identity>('/auth/login', 'POST', fields),
  register: (fields: { email: string; password: string; display_name: string }) =>
    write<Identity>('/auth/register', 'POST', fields),
  signOut: () => write<void>('/auth/logout', 'POST'),
  dashboard: (id: string, signal?: AbortSignal) => request<Dashboard>(`${workspacePath(id)}/dashboard`, { signal }),
  workflows: (workspace: string, q: string, offset: number, signal?: AbortSignal) => {
    const params = new URLSearchParams({ q, offset: String(offset), limit: '10' })
    return request<WorkflowPage>(`${workflowPath(workspace)}?${params}`, { signal })
  },
  workflow: (workspace: string, id: string, signal?: AbortSignal) =>
    request<Workflow>(workflowPath(workspace, id), { signal }),
  createWorkflow: (workspace: string, fields: WorkflowInput) =>
    write<Workflow>(workflowPath(workspace), 'POST', fields),
  updateWorkflow: (workspace: string, id: string, fields: WorkflowInput) =>
    write<Workflow>(workflowPath(workspace, id), 'PATCH', fields),
  deleteWorkflow: (workspace: string, id: string) => write<void>(workflowPath(workspace, id), 'DELETE'),
}
