import type { Json, JsonObject } from '../execution-api'

export type Position = { x: number; y: number }
export type Branch = string | boolean
export type NodeSpec = {
  id: string; type: string; config: JsonObject; label?: string | null;
  priority?: number; timeout_seconds?: number; retries?: number;
}
export type EdgeSpec = { source: string; target: string; port: string; when?: Branch | null }
export type FieldSpec = { type: string; required?: boolean }
export type OutputSpec = FieldSpec & { node: string; port?: string }
export type Graph = {
  nodes: NodeSpec[]; edges: EdgeSpec[]; layout: Record<string, Position>;
  input_schema: Record<string, FieldSpec>; output_schema: Record<string, OutputSpec>;
}
export type Schema = {
  type?: string; title?: string; description?: string; enum?: Json[]; default?: Json; format?: string;
  minimum?: number; maximum?: number; exclusiveMinimum?: number; minLength?: number; maxLength?: number;
  pattern?: string; required?: string[]; minItems?: number; maxItems?: number;
  properties?: Record<string, Schema>; anyOf?: Schema[]
}
export type NodeKind = {
  type: string; label: string; category: string; description: string; testable: boolean; enabled: boolean;
  branch_mode: 'boolean' | 'switch' | null; trigger: 'manual' | 'webhook' | 'schedule' | null;
  config: Schema; inputs: Schema; outputs: Schema
}
export type Issue = { code: string; message: string; nodes: string[] }
export const EMPTY: Graph = { nodes: [], edges: [], layout: {}, input_schema: {}, output_schema: {} }
export const nodePosition = (graph: Graph, id: string, index: number): Position =>
  graph.layout[id] ?? { x: 80 + (index % 3) * 240, y: 75 + Math.floor(index / 3) * 150 }
const identifier = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/
const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === 'object' && !Array.isArray(value))

export function parseGraph(raw: string): Graph {
  const value: unknown = JSON.parse(raw)
  if (!object(value) || !Array.isArray(value.nodes) || (value.edges !== undefined && !Array.isArray(value.edges))) {
    throw new Error('Choose a workflow JSON object with nodes and edges.')
  }
  const allowed = new Set(Object.keys(EMPTY))
  if (Object.keys(value).some((key) => !allowed.has(key))) throw new Error('The JSON contains an unsupported workflow field.')
  if (['layout', 'input_schema', 'output_schema'].some((key) => value[key] !== undefined && !object(value[key]))) {
    throw new Error('Layout and workflow schemas must be JSON objects.')
  }
  const nodes = value.nodes.map((node: unknown) => {
    if (!object(node) || typeof node.id !== 'string' || !identifier.test(node.id)
      || typeof node.type !== 'string' || !identifier.test(node.type)
      || (node.config !== undefined && !object(node.config))) throw new Error('Every node requires an ID, a type, and object configuration.')
    return { ...node, config: node.config ?? {} } as NodeSpec
  })
  if (new Set(nodes.map((node) => node.id)).size !== nodes.length) throw new Error('Node IDs must be unique.')
  const edges = (value.edges ?? []).map((edge: unknown) => {
    if (!object(edge) || typeof edge.source !== 'string' || typeof edge.target !== 'string'
      || !identifier.test(edge.source) || !identifier.test(edge.target)
      || (edge.port !== undefined && (typeof edge.port !== 'string' || !identifier.test(edge.port)))
      || (edge.when !== undefined && edge.when !== null && typeof edge.when !== 'boolean' && typeof edge.when !== 'string')) {
      throw new Error('Every edge must reference valid source and target IDs.')
    }
    return { ...edge, port: edge.port ?? 'value' } as EdgeSpec
  })
  if (nodes.length > 150 || edges.length > 512) throw new Error('A workflow can contain up to 150 nodes and 512 connections.')
  const layout: Record<string, Position> = {}
  for (const node of nodes) {
    const position = object(value.layout) ? value.layout[node.id] : null
    if (object(position) && typeof position.x === 'number' && typeof position.y === 'number'
      && Math.abs(position.x) <= 100000 && Math.abs(position.y) <= 100000) layout[node.id] = { x: position.x, y: position.y }
  }
  return {
    nodes, edges, layout,
    input_schema: (object(value.input_schema) ? value.input_schema : {}) as Record<string, FieldSpec>,
    output_schema: (object(value.output_schema) ? value.output_schema : {}) as Record<string, OutputSpec>,
  }
}

export const edgeKey = (edge: EdgeSpec) => JSON.stringify([edge.source, edge.target, edge.port, edge.when ?? null])

export function handles(node: NodeSpec, kind?: NodeKind): { id: string; port: string; label: string; when?: Branch }[] {
  if (kind?.branch_mode === 'boolean') return [
    { id: 'branch:true', label: 'True', port: 'value', when: true },
    { id: 'branch:false', label: 'False', port: 'value', when: false },
  ]
  if (kind?.branch_mode === 'switch') {
    const cases = object(node.config.cases) ? Object.keys(node.config.cases).filter((key) => key !== 'default') : []
    return [...cases, 'default'].map((name) => ({ id: `branch:${name}`, label: name, port: 'value', when: name }))
  }
  return Object.keys(kind?.outputs.properties ?? { value: {} }).map((port) => ({ id: port, label: port, port }))
}

export const sourceHandle = (edge: EdgeSpec) => edge.when === undefined || edge.when === null ? edge.port : `branch:${edge.when}`

function matches(schema: Schema, value: Json): boolean {
  if (schema.anyOf) return schema.anyOf.some((option) => matches(option, value))
  if (schema.enum && !schema.enum.some((item) => Object.is(item, value))) return false
  switch (schema.type) {
    case 'string': return typeof value === 'string' && value.length >= (schema.minLength ?? 0)
      && value.length <= (schema.maxLength ?? Infinity) && (!schema.pattern || new RegExp(schema.pattern).test(value))
    case 'integer':
      if (!Number.isInteger(value)) return false
      return (value as number) >= (schema.minimum ?? -Infinity) && (value as number) <= (schema.maximum ?? Infinity)
    case 'number': return typeof value === 'number' && Number.isFinite(value) && value >= (schema.minimum ?? -Infinity)
      && value <= (schema.maximum ?? Infinity) && (schema.exclusiveMinimum === undefined || value > schema.exclusiveMinimum)
    case 'boolean': return typeof value === 'boolean'
    case 'null': return value === null
    case 'object': return object(value)
    case 'array': return Array.isArray(value) && value.length >= (schema.minItems ?? 0) && value.length <= (schema.maxItems ?? Infinity)
    default: return true
  }
}

export function validateGraph(graph: Graph, library: Map<string, NodeKind>): Issue[] {
  const issues: Issue[] = []
  const add = (code: string, message: string, nodes: string[] = []) => issues.push({ code, message, nodes })
  if (!graph.nodes.length) add('empty_graph', 'Add at least one node.')
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]))
  const degrees = new Map([...nodes.keys()].map((id) => [id, 0]))
  const downstream = new Map([...nodes.keys()].map((id) => [id, [] as string[]]))
  const neighbors = new Map([...nodes.keys()].map((id) => [id, [] as string[]]))
  const seen = new Set<string>()
  for (const edge of graph.edges) {
    const source = nodes.get(edge.source)
    if (!source || !nodes.has(edge.target)) { add('dependency', 'A connection references a missing node.', [edge.source, edge.target]); continue }
    const kind = library.get(source.type)
    if (!kind?.outputs.properties?.[edge.port] || !handles(source, kind).some((port) => port.id === sourceHandle(edge))) {
      add('port', 'A connection requires an available output or branch.', [edge.source])
    }
    const key = edgeKey(edge)
    if (seen.has(key)) add('duplicate', 'This connection is duplicated.', [edge.source, edge.target])
    seen.add(key)
    downstream.get(edge.source)!.push(edge.target)
    neighbors.get(edge.source)!.push(edge.target)
    neighbors.get(edge.target)!.push(edge.source)
    degrees.set(edge.target, degrees.get(edge.target)! + 1)
  }
  for (const node of graph.nodes) {
    const kind = library.get(node.type)
    if (!kind || !kind.enabled) { add('kind', 'This node type is unavailable.', [node.id]); continue }
    const count = degrees.get(node.id) ?? 0
    const input = kind.inputs.properties?.values
    if (count < (input?.minItems ?? 0) || count > (input?.maxItems ?? 512)) {
      add('arity', `${kind.label} has an invalid number of incoming connections.`, [node.id])
    }
    for (const field of kind.config.required ?? []) {
      if (!(field in node.config)) add('required', `${field.replaceAll('_', ' ')} is required.`, [node.id])
    }
    for (const [field, value] of Object.entries(node.config)) {
      const schema = kind.config.properties?.[field]
      if (!schema || !matches(schema, value)) add('config', `Check the ${field.replaceAll('_', ' ')} setting.`, [node.id])
    }
  }
  const pending = [...degrees.entries()].filter(([, degree]) => degree === 0).map(([id]) => id)
  for (let index = 0; index < pending.length; index++) {
    for (const target of downstream.get(pending[index])!) {
      const degree = degrees.get(target)! - 1
      degrees.set(target, degree)
      if (!degree) pending.push(target)
    }
  }
  if (pending.length !== nodes.size) add('cycle', 'A circular dependency prevents this graph from running.', [...degrees].filter(([, value]) => value > 0).map(([id]) => id))
  const first = graph.nodes[0]?.id
  if (first) {
    const connected = new Set([first]); const visit = [first]
    for (let index = 0; index < visit.length; index++) {
      for (const id of neighbors.get(visit[index])!) if (!connected.has(id)) { connected.add(id); visit.push(id) }
    }
    const detached = [...nodes.keys()].filter((id) => !connected.has(id))
    if (detached.length) add('disconnected', 'Connect each group of nodes to the workflow.', detached)
  }
  for (const [name, binding] of Object.entries(graph.output_schema)) {
    const node = nodes.get(binding?.node)
    if (!node || !library.get(node.type)?.outputs.properties?.[binding.port ?? 'value']) {
      add('binding', `Output ${name} references a missing node or port.`, binding?.node ? [binding.node] : [])
    }
  }
  return issues
}
