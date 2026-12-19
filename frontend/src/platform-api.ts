import { request, write } from './api'
import type { Role, Workflow, Workspace } from './api'
import type { Graph, Schema } from './builder/model'
import type { JsonObject } from './execution-api'

export type Member = { id: string; display_name: string; email: string; role: Role }
export type Invite = { id: string; email: string; role: Role; expires_at: string; accepted_at: string | null; revoked_at: string | null; code?: string }
export type Connection = { id: string; alias: string; kind: string; revision: number; configured: boolean; check_status: string | null; error?: { message: string } | null }
export type Integration = { kind: string; label: string; setup: string; nodes: string[]; optional_project: boolean; schema: Schema }
export type Connections = { vault_available: boolean; catalog: Integration[]; connections: Connection[] }
export type Template = { slug: string; name: string; category: string; description: string; credentials: string[]; setup: string; sample: JsonObject; graph: Graph }
export type DeveloperKey = { id: string; name: string; prefix: string; scopes: string[]; expires_at: string; revoked_at: string | null; secret?: string }
export type Usage = { id: string; key_name: string; method: string; route: string; status: number; duration_ms: number; created_at: string }
export type Audit = { id: string; action: string; resource_name: string; actor: string | null; created_at: string }
export type Session = { id: string; current: boolean; created_at: string; expires_at: string }
export type Approval = { id: string; node_id: string; attempt: number; prompt: string; status: 'pending' | 'approved' | 'denied' | 'closed' }
const scope = (workspace: string, path: string) => `/workspaces/${workspace}${path}`
const conn = (workspace: string, alias: string) => scope(workspace, `/connections/${encodeURIComponent(alias)}`)
const approvals = (workspace: string, run: string) => scope(workspace, `/executions/${run}/approvals`)

export const platformApi = {
  createTeam: (name: string) => write<Workspace>('/workspaces', 'POST', { name }),
  members: (workspace: string, signal?: AbortSignal) => request<Member[]>(scope(workspace, '/members'), { signal }),
  changeMember: (workspace: string, member: string, role: Exclude<Role, 'owner'>) => write(scope(workspace, `/members/${member}`), 'PATCH', { role }),
  removeMember: (workspace: string, member: string) => write(scope(workspace, `/members/${member}`), 'DELETE'),
  invitations: (workspace: string, signal?: AbortSignal) => request<Invite[]>(scope(workspace, '/invitations'), { signal }),
  invite: (workspace: string, email: string, role: Exclude<Role, 'owner'>) => write<Invite>(scope(workspace, '/invitations'), 'POST', { email, role }),
  revokeInvite: (workspace: string, id: string) => write(scope(workspace, `/invitations/${id}`), 'DELETE'),
  accept: (code: string) => write<{ name: string }>('/invitations/accept', 'POST', { code }),
  sessions: (signal?: AbortSignal) => request<Session[]>('/auth/sessions', { signal }),
  revokeSession: (id: string) => write<void>(`/auth/sessions/${id}`, 'DELETE'),
  connections: (workspace: string, signal?: AbortSignal) => request<Connections>(scope(workspace, '/connections'), { signal }),
  createConnection: (workspace: string, alias: string, kind: string, configuration: JsonObject) =>
    write<Connection>(scope(workspace, '/connections'), 'POST', { alias, kind, configuration }),
  rotate: (workspace: string, alias: string, revision: number, configuration?: JsonObject) =>
    write<Connection>(conn(workspace, alias), 'PATCH', { revision, configuration }),
  revokeConnection: (workspace: string, alias: string) => write<void>(conn(workspace, alias), 'DELETE'),
  testConnection: (workspace: string, alias: string) => write<Connection>(`${conn(workspace, alias)}/test`, 'POST'),
  templates: (workspace: string, query: string, category: string, signal?: AbortSignal) => request<Template[]>(
    scope(workspace, `/templates?${new URLSearchParams({ q: query, category })}`), { signal }),
  importTemplate: (workspace: string, slug: string) => write<Workflow>(scope(workspace, `/templates/${slug}/import`), 'POST', {}),
  keys: (workspace: string, signal?: AbortSignal) => request<{ scopes: string[]; keys: DeveloperKey[] }>(scope(workspace, '/api-keys'), { signal }),
  createKey: (workspace: string, name: string, scopes: string[], expires_in_days: number) =>
    write<DeveloperKey>(scope(workspace, '/api-keys'), 'POST', { name, scopes, expires_in_days }),
  revokeKey: (workspace: string, id: string) => write<void>(scope(workspace, `/api-keys/${id}`), 'DELETE'),
  usage: (workspace: string, offset: number, signal?: AbortSignal) =>
    request<Usage[]>(scope(workspace, `/api-usage?offset=${offset}`), { signal }),
  audit: (workspace: string, offset: number, signal?: AbortSignal) =>
    request<Audit[]>(scope(workspace, `/audit?offset=${offset}`), { signal }),
  approvals: (workspace: string, run: string, signal?: AbortSignal) => request<Approval[]>(approvals(workspace, run), { signal }),
  decide: (workspace: string, run: string, id: string, approved: boolean) =>
    write<Approval>(`${approvals(workspace, run)}/${id}`, 'POST', { approved }),
}
