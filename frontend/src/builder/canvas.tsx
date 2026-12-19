import { Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, SelectionMode, useReactFlow, useUpdateNodeInternals } from '@xyflow/react'
import type { Connection, Edge, Node, NodeProps, XYPosition } from '@xyflow/react'
import { AlertTriangle, BrainCircuit, Braces, Database, FileText, GitBranch, Globe2, MessagesSquare, Play, Plug, Workflow } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import type { DragEvent } from 'react'
import type { TaskStatus } from '../execution-api'
import { useLayout } from '../state'
import { handles, nodePosition, sourceHandle } from './model'
import type { EdgeSpec, Graph, Issue, NodeKind, NodeSpec } from './model'

export const categories = ['Triggers', 'Logic', 'Data', 'HTTP', 'Database', 'Files', 'Communication', 'Integrations', 'AI-ready']
const categoryIcons: Record<string, typeof Workflow> = {
  Triggers: Play, Logic: GitBranch, Data: Braces, HTTP: Globe2,
  Database, Files: FileText, Communication: MessagesSquare, Integrations: Plug, 'AI-ready': BrainCircuit,
}
export function CategoryIcon({ category, size }: { category?: string; size: number }) {
  const Icon = categoryIcons[category ?? ''] ?? Workflow
  return <Icon size={size} aria-hidden />
}

type CanvasNode = Node<{ spec: NodeSpec; kind?: NodeKind; error: boolean; status?: TaskStatus }, 'forge'>
type CanvasEdge = Edge<{ index: number }>
type NodeDimensions = { width: number; height: number }

function ForgeNode({ id, data, selected }: NodeProps<CanvasNode>) {
  const { spec, kind, error, status } = data
  const ports = handles(spec, kind)
  const portKey = ports.map((port) => port.id).join('|')
  const update = useUpdateNodeInternals()
  useEffect(() => { update(id) }, [id, portKey, update])
  const input = kind?.inputs.properties?.values
  return <article data-testid={`canvas-node-${id}`} className={`forge-node${selected ? ' selected' : ''}${error ? ' invalid' : ''}`} style={{ minHeight: Math.max(66, 32 + 22 * ports.length) }}>
    {input?.maxItems !== 0 && <Handle id="input" type="target" position={Position.Left} aria-label="Input" />}
    <div className="forge-node-heading"><span className="forge-type-icon"><CategoryIcon category={kind?.category} size={16} /></span>
      <div><strong>{spec.label || kind?.label || spec.type}</strong><small>{spec.id}</small></div>
      {error && <AlertTriangle size={15} className="forge-error" aria-label="Validation error" />}
    </div>
    {status && <div className={`forge-node-status status-${status}`}>{status}</div>}
    {ports.map((port, index) => <div key={port.id} className="forge-port" style={{ top: 36 + 22 * index }}>
      {(ports.length > 1 || port.when !== undefined) && <span>{port.label}</span>}
      <Handle id={port.id} type="source" position={Position.Right} aria-label={`Output ${port.label}`} />
    </div>)}
  </article>
}

const nodeTypes = { forge: ForgeNode }
export const nodeDragType = 'application/x-flowforge-node'

export function GraphCanvas({
  graph, library, issues, selected, selectedEdge, writable, statuses, onSelect, onEdge, onConnect, onMove, onDropNode,
}: {
  graph: Graph; library: Map<string, NodeKind>; issues: Issue[]; selected: string[]; selectedEdge: number | null;
  writable: boolean; statuses: Map<string, TaskStatus>; onSelect: (ids: string[]) => void; onEdge: (index: number | null) => void;
  onConnect: (edge: EdgeSpec, index?: number) => void; onMove: (positions: Record<string, XYPosition>) => void;
  onDropNode: (kind: string, position: XYPosition) => void;
}) {
  const instance = useReactFlow<CanvasNode, CanvasEdge>()
  const theme = useLayout((state) => state.theme)
  const [dragPositions, setDragPositions] = useState<Record<string, XYPosition>>({})
  const [measurements, setMeasurements] = useState(new Map<string, NodeDimensions>())
  const invalid = useMemo(() => new Set(issues.flatMap((item) => item.nodes)), [issues])
  const nodes: CanvasNode[] = graph.nodes.map((spec, index) => ({
    id: spec.id, type: 'forge', position: dragPositions[spec.id] ?? nodePosition(graph, spec.id, index),
    measured: measurements.get(spec.id),
    selected: selected.includes(spec.id), ariaLabel: spec.label || library.get(spec.type)?.label || spec.id,
    data: { spec, kind: library.get(spec.type), error: invalid.has(spec.id), status: statuses.get(spec.id) },
  }))
  const edges: CanvasEdge[] = graph.edges.map((edge, index) => ({
    id: String(index), source: edge.source, target: edge.target, sourceHandle: sourceHandle(edge), targetHandle: 'input',
    selected: index === selectedEdge, data: { index }, label: edge.when !== undefined && edge.when !== null ? String(edge.when) : edge.port !== 'value' ? edge.port : undefined,
    markerEnd: { type: MarkerType.ArrowClosed }, labelShowBg: true,
    labelStyle: { fill: 'var(--muted)', fontSize: 11 }, labelBgStyle: { fill: 'var(--surface-raised)' },
  }))
  function connect(connection: Connection, index?: number) {
    if (!writable || connection.source === connection.target) return
    const spec = graph.nodes.find((node) => node.id === connection.source)
    const port = spec && handles(spec, library.get(spec.type)).find((handle) => handle.id === (connection.sourceHandle ?? 'value'))
    if (!port) return
    onConnect({ source: connection.source, target: connection.target, port: port.port, when: port.when }, index)
  }

  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    const type = event.dataTransfer.getData(nodeDragType)
    if (writable && library.get(type)?.enabled) onDropNode(type, instance.screenToFlowPosition({ x: event.clientX, y: event.clientY }))
  }

  return <div className="forge-canvas" data-testid="workflow-canvas" onDragOver={(event) => {
    if (writable) { event.preventDefault(); event.dataTransfer.dropEffect = 'copy' }
  }} onDrop={drop}>
    <ReactFlow<CanvasNode, CanvasEdge>
      nodes={nodes} edges={edges} nodeTypes={nodeTypes} nodesDraggable={writable} nodesConnectable={writable}
      edgesReconnectable={writable} deleteKeyCode={null} selectionMode={SelectionMode.Partial} multiSelectionKeyCode={['Control', 'Meta']}
      onConnect={connect} onReconnect={(edge, connection) => connect(connection, edge.data?.index)}
      onNodesChange={(changes) => {
        const selectedIds = new Set(selected)
        const moved: Record<string, XYPosition> = {}
        const resized = new Map<string, NodeDimensions>()
        let selectionChanged = false
        for (const change of changes) {
          if (change.type === 'position' && change.position && writable) moved[change.id] = change.position
          if (change.type === 'dimensions' && change.dimensions) resized.set(change.id, change.dimensions)
          if (change.type === 'select') {
            selectionChanged = true
            if (change.selected) selectedIds.add(change.id)
            else selectedIds.delete(change.id)
          }
        }
        if (resized.size) {
          // Keep measured sizes when live status updates replace controlled node objects.
          setMeasurements((previous) => new Map(nodes.flatMap(({ id }) => {
            const size = resized.get(id) ?? previous.get(id)
            return size ? [[id, size] as const] : []
          })))
        }
        if (Object.keys(moved).length) {
          if (changes.some((change) => change.type === 'position' && change.dragging)) setDragPositions((before) => ({ ...before, ...moved }))
          else { onMove(moved); setDragPositions({}) }
        }
        if (selectionChanged) onSelect([...selectedIds])
      }}
      onNodeClick={() => onEdge(null)}
      onEdgeClick={(_, edge) => onEdge(edge.data?.index ?? null)}
      onPaneClick={() => { onSelect([]); onEdge(null) }}
      minZoom={0.15} maxZoom={2.5} fitView fitViewOptions={{ padding: 0.22, maxZoom: 1.2 }}
      colorMode={theme} proOptions={{ hideAttribution: true }}>
      <Background gap={20} size={1} />
      <Controls />
      <MiniMap pannable zoomable nodeColor={(node) => node.selected ? 'var(--accent)' : 'var(--canvas-overview-node)'} />
    </ReactFlow>
    {graph.nodes.length === 0 && <div className="forge-empty"><Workflow size={26} /><strong>Start with a node</strong><p>Drag a node onto the canvas or select one in the library.</p></div>}
  </div>
}
