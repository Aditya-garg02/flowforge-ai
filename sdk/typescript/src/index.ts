export type Json = null | boolean | number | string | Json[] | JsonObject
export type JsonObject = { [key: string]: Json }
export type Workflow = { id: string; workspace_id: string; name: string; description: string }
export type Run = { id: string; workflow_id: string; version: number; status: string }
export type WorkflowPage = { items: Workflow[]; total: number; limit: number; offset: number }
export type Draft = { graph: JsonObject; revision: number }

const identifier = (value: string) => {
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value)) throw new Error('Use a resource UUID.')
  return value
}

export class FlowForgeError extends Error {
  readonly status: number
  readonly code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export class FlowForgeClient {
  #base: string
  #workspace: string
  #token: string
  #timeout: number

  constructor(baseUrl: string, workspaceId: string, apiKey: string, timeoutMs = 15000) {
    const target = new URL(baseUrl)
    const loopback = target.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(target.hostname)
    if ((!loopback && target.protocol !== 'https:') || target.username || target.password || target.search || target.hash) {
      throw new Error('Use an HTTPS origin or HTTP on loopback.')
    }
    this.#base = baseUrl.replace(/\/+$/, '') + '/api/v1'
    this.#workspace = '/workspaces/' + identifier(workspaceId)
    this.#token = apiKey
    this.#timeout = timeoutMs
  }

  async #request<T>(method: string, path: string, body?: JsonObject, options: { key?: string; bearer?: string } = {}): Promise<T> {
    const headers: Record<string, string> = { Accept: 'application/json', Authorization: `Bearer ${options.bearer ?? this.#token}` }
    if (method !== 'GET') headers['X-FlowForge-Request'] = '1'
    if (body) headers['Content-Type'] = 'application/json'
    if (options.key) headers['Idempotency-Key'] = options.key
    const response = await fetch(this.#base + path, { method, headers, body: body ? JSON.stringify(body) : undefined,
      redirect: 'error', signal: AbortSignal.timeout(this.#timeout) })
    if (!response.ok) {
      const json = await response.json().catch(() => null)
      throw new FlowForgeError(response.status, json?.error?.code ?? 'http_error', json?.error?.message ?? `FlowForge returned HTTP ${response.status}.`)
    }
    return response.status === 204 ? undefined as T : await response.json() as T
  }

  #workflow(id: string) { return `${this.#workspace}/workflows/${identifier(id)}` }
  #execution(id: string) { return `${this.#workspace}/executions/${identifier(id)}` }

  workflows(search = '', offset = 0, limit = 20) {
    return this.#request<WorkflowPage>('GET', `${this.#workspace}/workflows?${new URLSearchParams({ q: search, offset: String(offset), limit: String(limit) })}`)
  }
  createWorkflow(name: string, description = '') {
    return this.#request<Workflow>('POST', this.#workspace + '/workflows', { name, description })
  }
  draft(workflow: string) { return this.#request<Draft>('GET', this.#workflow(workflow) + '/draft') }
  saveDraft(workflow: string, graph: JsonObject, revision: number) {
    return this.#request<Draft>('PATCH', this.#workflow(workflow) + '/draft', { graph, revision })
  }
  publish(workflow: string, definition: JsonObject) {
    return this.#request<{ number: number; definition: JsonObject }>('POST', this.#workflow(workflow) + '/versions', definition)
  }
  start(workflow: string, inputs: JsonObject = {}, version?: number, key?: string) {
    return this.#request<Run>('POST', this.#workflow(workflow) + '/executions', { inputs, version: version ?? null }, { key })
  }
  execution(id: string) { return this.#request<Run & JsonObject>('GET', this.#execution(id)) }
  task(id: string, node: string) {
    if (!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(node)) throw new Error('Use a node identifier.')
    return this.#request<JsonObject>('GET', this.#execution(id) + '/tasks/' + node)
  }
  control(id: string, action: 'pause' | 'resume' | 'retry' | 'cancel') {
    return this.#request<Run>('POST', this.#execution(id) + '/' + action)
  }
  webhook(trigger: string, bearer: string, inputs?: JsonObject, method: 'POST' | 'PUT' | 'PATCH' | 'DELETE' = 'POST', key?: string) {
    if (!bearer) throw new Error('Use the deployment webhook token.')
    return this.#request<JsonObject>(method, '/webhooks/' + identifier(trigger), inputs, { bearer, key })
  }
}
