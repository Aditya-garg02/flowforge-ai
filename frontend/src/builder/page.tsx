import '@xyflow/react/dist/style.css'
import './styles.css'
import dagre from '@dagrejs/dagre'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ReactFlowProvider, useReactFlow } from '@xyflow/react'
import { ArrowLeft, Braces, Check, CircleHelp, Clipboard, Copy, Download, FileUp, GitCommit, History, Layers2, Maximize, Pause, Play, Redo2, Save, Square, Undo2, Upload, Workflow, Zap } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, ApiError } from '../api'
import type { Workflow as WorkflowRecord } from '../api'
import { Alert, ErrorPanel, Loading, Missing, Modal } from '../components'
import { active, executionApi } from '../execution-api'
import { runKey, useExecutionStream } from '../monitoring'
import type { JsonObject, TaskStatus } from '../execution-api'
import { canEdit, canOperate, useWorkspace } from '../shell'
import { useToasts, workspaceKey } from '../state'
import { builderApi } from './api'
import type { Draft } from './api'
import { GraphCanvas } from './canvas'
import { FilesDialog, RunDialog, SchemaDialog, TestDialog, TriggersDialog, VersionsDialog } from './dialogs'
import { edgeKey, EMPTY, handles, nodePosition, parseGraph, validateGraph } from './model'
import type { EdgeSpec, Graph, Issue, NodeKind, NodeSpec, Position } from './model'
import { Inspector, Palette } from './panels'

type Dialog = 'versions' | 'run' | 'schemas' | 'files' | 'test' | 'triggers' | 'help' | 'reload' | 'import'
type SaveState = 'saved' | 'dirty' | 'saving' | 'error'
const newId = (type: string) => `${type.slice(0, 34)}-${crypto.randomUUID().slice(0, 8)}`
const message = (error: unknown) => error instanceof Error ? error : new Error('The operation failed.')

export default function BuilderPage() {
  const workspace = useWorkspace()
  const { id } = useParams()
  const query = useQuery({ queryKey: [...workspaceKey(workspace.id), 'workflow', id],
    queryFn: ({ signal }) => api.workflow(workspace.id, id!, signal), enabled: Boolean(id) })
  const draft = useQuery({ queryKey: ['forge-draft', workspace.id, id],
    queryFn: ({ signal }) => builderApi.draft(workspace.id, id!, signal), enabled: Boolean(id) })
  const library = useQuery({ queryKey: ['forge-library'], queryFn: ({ signal }) => builderApi.nodes(signal), staleTime: 300_000 })
  const error = query.error ?? draft.error ?? library.error
  if (!id || error instanceof ApiError && [404, 422].includes(error.status)) return <Missing title="Workflow not found" />
  if (error) return <ErrorPanel error={error} retry={() => { void query.refetch(); void draft.refetch(); void library.refetch() }} />
  if (!query.data || !draft.data || !library.data) return <Loading label="Loading workflow builder" />
  return <ReactFlowProvider key={`${workspace.id}/${id}`}><Editor workspace={workspace.id} writable={canEdit(workspace)}
    operational={canOperate(workspace)} workflow={query.data} initial={draft.data} kinds={library.data} /></ReactFlowProvider>
}

function Editor({ workspace, workflow, initial, kinds, writable, operational }: {
  workspace: string; workflow: WorkflowRecord; initial: Draft; kinds: NodeKind[]; writable: boolean; operational: boolean;
}) {
  const id = workflow.id
  const cache = useQueryClient()
  const navigate = useNavigate()
  const toast = useToasts((state) => state.show)
  const flow = useReactFlow()
  const [graph, setGraph] = useState(initial.graph)
  const document = useRef(initial.graph)
  const saved = useRef(initial.graph)
  const revision = useRef(initial.revision)
  const inFlight = useRef<Promise<boolean> | null>(null)
  const conflict = useRef(false)
  const history = useRef<{ past: Graph[]; future: Graph[] }>({ past: [], future: [] })
  const clipboard = useRef<Graph | undefined>(undefined)
  const [saveStatus, setSaveStatus] = useState<SaveState>('saved')
  const [saveError, setSaveError] = useState<Error>()
  const [hasConflict, setHasConflict] = useState(false)
  const [historyState, setHistoryState] = useState({ undo: false, redo: false })
  const [error, setError] = useState<Error>()
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const [edgeIndex, setEdgeIndex] = useState<number | null>(null)
  const [dialog, setDialog] = useState<Dialog>()
  const [runId, setRunId] = useState<string>()
  const [serverIssues, setServerIssues] = useState<Issue[]>([])
  const [imported, setImported] = useState<Graph>()
  const inputRef = useRef<HTMLInputElement>(null)
  const library = useMemo(() => new Map(kinds.map((kind) => [kind.type, kind])), [kinds])
  const issues = useMemo(() => [...validateGraph(graph, library), ...serverIssues], [graph, library, serverIssues])
  const node = selected.length === 1 ? graph.nodes.find((item) => item.id === selected[0]) : undefined
  const edge = edgeIndex !== null ? graph.edges[edgeIndex] : undefined
  const edgeSource = edge && graph.nodes.find((item) => item.id === edge.source)
  const close = () => setDialog(undefined)
  const parsedVersionKey = ['forge-latest', workspace, id]
  const latest = useQuery({ queryKey: parsedVersionKey, queryFn: ({ signal }) => executionApi.versions(workspace, id, 0, signal) })
  const latestVersion = latest.data?.[0]?.number
  const live = useExecutionStream(workspace, runId)
  const run = useQuery({ queryKey: runKey(workspace, runId ?? ''), queryFn: ({ signal }) => executionApi.inspect(workspace, runId!, signal),
    enabled: Boolean(runId), refetchInterval: (query) => !live.online && (!query.state.data || active(query.state.data.status)) ? 1500 : false })
  const taskInRun = run.data?.tasks.find((item) => item.node_id === node?.id)
  const task = useQuery({ queryKey: ['forge-task', workspace, runId, taskInRun?.node_id, taskInRun?.status, taskInRun?.attempt],
    queryFn: ({ signal }) => executionApi.task(workspace, runId!, taskInRun!.node_id, signal), enabled: Boolean(taskInRun),
    refetchInterval: taskInRun && ['running', 'ready', 'retrying', 'pending'].includes(taskInRun.status) ? 1200 : false })
  const statuses = new Map<string, TaskStatus>(run.data?.tasks.map((item) => [item.node_id, item.status]))

  const save = useCallback((): Promise<boolean> => {
    if (inFlight.current) return inFlight.current
    if (!writable || conflict.current || saved.current === document.current) return Promise.resolve(!conflict.current)
    setSaveStatus('saving'); setSaveError(undefined)
    const saving = (async () => {
      try {
        while (saved.current !== document.current) {
          const snapshot = document.current
          const result = await builderApi.save(workspace, id, { graph: snapshot, revision: revision.current })
          revision.current = result.revision
          saved.current = snapshot
          cache.setQueryData(['forge-draft', workspace, id], result)
        }
        setSaveStatus('saved')
        return true
      } catch (err) {
        conflict.current = err instanceof ApiError && err.status === 409
        setHasConflict(conflict.current)
        setSaveError(message(err)); setSaveStatus('error')
        return false
      } finally { inFlight.current = null }
    })()
    inFlight.current = saving
    return saving
  }, [cache, workspace, id, writable])

  useEffect(() => {
    if (saveStatus !== 'dirty') return
    const timeout = window.setTimeout(() => void save(), 650)
    return () => window.clearTimeout(timeout)
  }, [graph, saveStatus, save])
  useEffect(() => () => { void save() }, [save])
  useEffect(() => {
    function unload(event: BeforeUnloadEvent) {
      if (saved.current !== document.current) { event.preventDefault(); event.returnValue = '' }
    }
    window.addEventListener('beforeunload', unload)
    return () => window.removeEventListener('beforeunload', unload)
  }, [])

  function show(next: Graph) {
    document.current = next; setGraph(next); setServerIssues([])
    setHistoryState({ undo: history.current.past.length > 0, redo: history.current.future.length > 0 })
    if (!conflict.current) { setSaveStatus('dirty'); setSaveError(undefined) }
  }
  function commit(next: Graph) {
    if (!writable || JSON.stringify(document.current) === JSON.stringify(next)) return
    history.current.past = [...history.current.past.slice(-69), document.current]
    history.current.future = []
    show(next)
  }
  function travel(forward: boolean) {
    if (!writable) return
    const { past, future } = history.current
    const next = forward ? future.pop() : past.pop()
    if (!next) return
    if (forward) past.push(document.current)
    else future.push(document.current)
    setSelected([]); setEdgeIndex(null); show(next)
  }

  function add(type: string, position?: Position) {
    if (!writable || !library.get(type)?.enabled) return
    const current = document.current
    if (current.nodes.length >= 150) { setError(new Error('A workflow can contain up to 150 nodes.')); return }
    const item: NodeSpec = { id: newId(type), type, config: {} }
    const location = position ?? nodePosition(current, item.id, current.nodes.length)
    commit({ ...current, nodes: [...current.nodes, item], layout: { ...current.layout, [item.id]: location } })
    setSelected([item.id]); setEdgeIndex(null)
    if (current.nodes.length === 0 && !position) requestAnimationFrame(() => void flow.fitView({ padding: 0.3, maxZoom: 1.2 }))
  }

  function connect(next: EdgeSpec, index?: number) {
    const current = document.current
    if (current.edges.some((existing, i) => i !== index && edgeKey(existing) === edgeKey(next))) return
    if (index === undefined && current.edges.length >= 512) { setError(new Error('A workflow can contain up to 512 connections.')); return }
    commit({ ...current, edges: index === undefined ? [...current.edges, next] : current.edges.map((item, i) => i === index ? next : item) })
  }

  function remove() {
    const current = document.current
    if (edgeIndex !== null) {
      commit({ ...current, edges: current.edges.filter((_, index) => index !== edgeIndex) })
      setEdgeIndex(null); return
    }
    if (!selected.length) return
    const keep = (nodeId: string) => !selected.includes(nodeId)
    commit({ ...current, nodes: current.nodes.filter((item) => keep(item.id)),
      edges: current.edges.filter((item) => keep(item.source) && keep(item.target)),
      layout: Object.fromEntries(Object.entries(current.layout).filter(([key]) => keep(key))),
      output_schema: Object.fromEntries(Object.entries(current.output_schema).filter(([, spec]) => keep(spec.node))) })
    setSelected([])
  }

  function selection(): Graph {
    const current = document.current
    const set = new Set(selected)
    return { ...EMPTY, nodes: current.nodes.filter((item) => set.has(item.id)),
      edges: current.edges.filter((item) => set.has(item.source) && set.has(item.target)),
      layout: Object.fromEntries(current.nodes.flatMap((item, i) => set.has(item.id) ? [[item.id, nodePosition(current, item.id, i)]] : [])) }
  }
  function paste(from: Graph) {
    if (!from.nodes.length) return
    const current = document.current
    if (from.nodes.length + current.nodes.length > 150 || from.edges.length + current.edges.length > 512) {
      setError(new Error('The pasted selection exceeds the workflow size limit.')); return
    }
    const ids = new Map(from.nodes.map((item) => [item.id, newId(item.type)]))
    const items = from.nodes.map((item) => ({ ...item, id: ids.get(item.id)! }))
    const edges = from.edges.filter((item) => ids.has(item.source) && ids.has(item.target))
      .map((item) => ({ ...item, source: ids.get(item.source)!, target: ids.get(item.target)! }))
    const layout = Object.fromEntries(from.nodes.map((item, index) => {
      const position = nodePosition(from, item.id, index)
      return [ids.get(item.id)!, { x: position.x + 40, y: position.y + 65 }]
    }))
    commit({ ...current, nodes: [...current.nodes, ...items], edges: [...current.edges, ...edges], layout: { ...current.layout, ...layout } })
    setEdgeIndex(null); setSelected(items.map((item) => item.id))
  }
  function copy() {
    if (!selected.length) return
    clipboard.current = selection()
    void navigator.clipboard?.writeText(JSON.stringify(clipboard.current)).catch(() => {})
    toast('Selection copied')
  }
  async function pasteClipboard() {
    if (clipboard.current) { paste(clipboard.current); return }
    try {
      const raw = await navigator.clipboard?.readText()
      if (raw) paste(parseGraph(raw))
    } catch (err) { setError(message(err)) }
  }

  function layout() {
    const current = document.current
    const model = new dagre.graphlib.Graph().setGraph({ rankdir: 'LR', ranksep: 96, nodesep: 38 }).setDefaultEdgeLabel(() => ({}))
    for (const item of current.nodes) {
      model.setNode(item.id, { width: 192, height: Math.max(66, 32 + 22 * handles(item, library.get(item.type)).length) })
    }
    for (const item of current.edges) if (model.hasNode(item.source) && model.hasNode(item.target)) model.setEdge(item.source, item.target)
    dagre.layout(model)
    commit({ ...current, layout: Object.fromEntries(model.nodes().map((key) => {
      const node = model.node(key)
      return [key, { x: node.x - node.width / 2, y: node.y - node.height / 2 }]
    })) })
    requestAnimationFrame(() => void flow.fitView({ padding: 0.2, duration: 220, maxZoom: 1.2 }))
  }

  async function act(job: () => Promise<unknown>) {
    setError(undefined); setBusy(true)
    try { await job() } catch (err) { setError(message(err)) } finally { setBusy(false) }
  }
  async function validate(publish = false) {
    const snapshot = document.current
    const result = await builderApi.validate(workspace, id, snapshot)
    if (document.current === snapshot) setServerIssues(result.issues)
    if (!result.valid) return
    if (!publish) { toast('Workflow is valid'); return }
    if (!await save()) return
    if (document.current !== snapshot) throw new Error('The draft changed during validation. Publish the updated draft when ready.')
    const version = await executionApi.publish(workspace, id, snapshot as unknown as JsonObject)
    await Promise.all([cache.invalidateQueries({ queryKey: parsedVersionKey }), cache.invalidateQueries({ queryKey: ['forge-versions', workspace, id] })])
    toast(`Version ${version.number} published`)
  }

  async function exportJson() {
    const safe = await builderApi.export(workspace, id, document.current)
    const url = URL.createObjectURL(new Blob([JSON.stringify(safe, null, 2)], { type: 'application/json' }))
    const link = window.document.createElement('a')
    link.href = url; link.download = `${workflow.name.replace(/[^a-z0-9_-]+/gi, '-').slice(0, 75) || 'workflow'}.json`; link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 500)
  }
  async function readImport(file: File) {
    if (file.size > 256 * 1024) throw new Error('Workflow imports are limited to 256 KiB.')
    const next = parseGraph(await file.text())
    setImported(next); setDialog('import')
  }
  function restore(next: Graph) {
    commit(next); setEdgeIndex(null); setSelected([])
    requestAnimationFrame(() => void flow.fitView({ padding: 0.24, maxZoom: 1.2 }))
  }

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!writable || dialog) return
      const key = event.key.toLowerCase()
      const modifier = event.ctrlKey || event.metaKey
      if (modifier && key === 's') { event.preventDefault(); void save(); return }
      const target = event.target
      if (target instanceof HTMLElement && target.closest('input, textarea, select, [contenteditable=true]')) return
      if (modifier && key === 'z') { event.preventDefault(); travel(event.shiftKey) }
      if (modifier && key === 'y') { event.preventDefault(); travel(true) }
      if (modifier && key === 'a') { event.preventDefault(); setSelected(document.current.nodes.map((item) => item.id)); setEdgeIndex(null) }
      if (modifier && key === 'c' && selected.length) { event.preventDefault(); copy() }
      if (modifier && key === 'v') { event.preventDefault(); void pasteClipboard() }
      if (modifier && key === 'd') { event.preventDefault(); paste(selection()) }
      if (key === 'delete' || key === 'backspace') { event.preventDefault(); remove() }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  })

  const common = { workspace, id, close }
  const runStatus = run.data?.status
  const locked = !writable || busy
  const displayLink = `/workflows/${id}`
  return <section className="forge-editor" aria-label="Workflow builder">
    <div className="forge-top">
      <div className="forge-title"><Link className="icon-button" aria-label="Workflow details" title="Workflow details" to={displayLink}
        onClick={(event) => { if (saved.current !== document.current) { event.preventDefault(); void save().then((ok) => { if (ok) navigate(displayLink) }) } }}>
        <ArrowLeft size={18} /></Link><span className="forge-type-icon"><Workflow size={18} /></span>
        <div><h1>{workflow.name}</h1><p>Workflow builder</p></div></div>
      <div className="forge-actions">
        <span className="forge-save-state" role="status">{!writable ? 'Read only' : ({ saved: 'Draft saved', dirty: 'Unsaved changes', saving: 'Saving…', error: 'Draft save failed' }[saveStatus])}</span>
        <button className="button secondary small" onClick={() => void save()} disabled={locked || saveStatus === 'saved' || saveStatus === 'saving' || hasConflict}><Save size={15} /> Save draft</button>
        <button className="button secondary small" onClick={() => void act(() => validate(true))} disabled={locked || hasConflict}><GitCommit size={16} /> Publish</button>
        <button className="button primary small" disabled={!operational || busy || !latestVersion} onClick={() => setDialog('run')}><Play size={15} /> Run</button>
      </div>
    </div>
    {(error ?? latest.error ?? run.error ?? saveError) && <div className="forge-banner"><Alert error={(error ?? latest.error ?? run.error ?? saveError)!} />
      {hasConflict && <button className="button secondary small" onClick={() => setDialog('reload')}>Reload shared draft</button>}</div>}
    <div className="forge-toolbar" role="toolbar" aria-label="Canvas tools">
      <div className="forge-actions">
        <button className="icon-button" title="Undo (Ctrl+Z)" aria-label="Undo" disabled={locked || !historyState.undo} onClick={() => travel(false)}><Undo2 size={17} /></button>
        <button className="icon-button" title="Redo (Ctrl+Shift+Z)" aria-label="Redo" disabled={locked || !historyState.redo} onClick={() => travel(true)}><Redo2 size={17} /></button>
        <button className="icon-button" title="Copy selection" aria-label="Copy selection" disabled={!selected.length} onClick={copy}><Copy size={16} /></button>
        <button className="icon-button" title="Paste nodes" aria-label="Paste nodes" disabled={locked} onClick={() => void pasteClipboard()}><Clipboard size={16} /></button>
        <button className="icon-button" title="Duplicate selection (Ctrl+D)" aria-label="Duplicate selection" disabled={locked || !selected.length} onClick={() => paste(selection())}><Layers2 size={16} /></button>
        <button className="icon-button" title="Fit canvas" aria-label="Fit canvas" onClick={() => void flow.fitView({ padding: 0.24, duration: 220, maxZoom: 1.2 })}><Maximize size={16} /></button>
        <button className="button forge-tool" disabled={locked || !graph.nodes.length} onClick={layout}>Auto-layout</button>
        <button className="button forge-tool" disabled={busy} onClick={() => void act(() => validate())}><Check size={16} /> Validate</button>
        <Link className="button forge-tool" to={`/studio?optimize=${id}`} onClick={(event) => {
          if (saved.current !== document.current) {
            event.preventDefault()
            void save().then((ok) => { if (ok) navigate(`/studio?optimize=${id}`) })
          }
        }}>Optimize</Link>
      </div>
      <div className="forge-actions">
        <button className="button forge-tool" onClick={() => setDialog('versions')}><History size={16} /> Versions{latestVersion ? ` · v${latestVersion}` : ''}</button>
        <button className="icon-button" title="Workflow schemas" aria-label="Workflow schemas" onClick={() => setDialog('schemas')}><Braces size={16} /></button>
        <button className="icon-button" title="Trigger deployments" aria-label="Trigger deployments" onClick={() => setDialog('triggers')}><Zap size={16} /></button>
        <button className="icon-button" title="Workspace files" aria-label="Workspace files" onClick={() => setDialog('files')}><FileUp size={16} /></button>
        <button className="icon-button" title="Import JSON" aria-label="Import JSON" disabled={locked} onClick={() => inputRef.current?.click()}><Upload size={16} /></button>
        <input type="file" hidden ref={inputRef} aria-label="Workflow JSON file" accept=".json,application/json" onChange={(event) => {
          const file = event.target.files?.[0]; event.target.value = ''; if (file) void act(() => readImport(file))
        }} />
        <button className="icon-button" title="Export JSON" aria-label="Export JSON" onClick={() => void act(exportJson)}><Download size={16} /></button>
        <button className="icon-button" title="Duplicate workflow" aria-label="Duplicate workflow" disabled={locked} onClick={() => void act(async () => {
          if (!await save()) return
          const copy = await builderApi.duplicate(workspace, id)
          await cache.invalidateQueries({ queryKey: workspaceKey(workspace) }); navigate(`/workflows/${copy.id}/builder`)
        })}><Copy size={16} /></button>
        <button className="icon-button" title="Canvas shortcuts" aria-label="Canvas shortcuts" onClick={() => setDialog('help')}><CircleHelp size={16} /></button>
      </div>
    </div>
    {run.data && <div className="forge-runbar">
      <span>Execution v{run.data.version} <strong className={`status-${runStatus}`}>{runStatus}</strong> · {live.online ? 'Live' : 'REST updates'}</span>
      <Link className="back-link" to={`/executions/${run.data.id}`}>Run details</Link>
      {operational && runStatus && active(runStatus) && <>
        <button className="button secondary small" disabled={busy} onClick={() => void act(async () => {
          await executionApi.changeRun(workspace, run.data.id, runStatus === 'paused' ? 'resume' : 'pause'); await run.refetch()
        })}><Pause size={14} /> {runStatus === 'paused' ? 'Resume' : 'Pause'}</button>
        <button className="button danger-outline small" disabled={busy} onClick={() => void act(async () => {
          await executionApi.cancel(workspace, run.data.id); await run.refetch()
        })}><Square size={14} /> Cancel run</button>
      </>}
    </div>}
    <div className="forge-workspace">
      <Palette kinds={kinds} writable={writable} add={add} />
      <GraphCanvas graph={graph} library={library} issues={issues} selected={selected} selectedEdge={edgeIndex} writable={writable}
        statuses={statuses} onSelect={setSelected} onEdge={(index) => { setEdgeIndex(index); if (index !== null) setSelected([]) }}
        onConnect={connect} onMove={(positions) => commit({ ...document.current, layout: { ...document.current.layout, ...positions } })} onDropNode={add} />
      <Inspector {...{ node, edge, issues, workspace, writable }} kind={node && library.get(node.type)} source={edgeSource}
        sourceKind={edgeSource && library.get(edgeSource.type)} count={selected.length} task={task.data} taskError={task.error}
        taskLoading={Boolean(taskInRun && task.isPending)}
        targets={graph.nodes.filter((item) => item.id !== node?.id && library.get(item.type)?.inputs.properties?.values.maxItems !== 0)}
        addEdge={connect}
        change={(next) => commit({ ...document.current, nodes: document.current.nodes.map((item) => item.id === next.id ? next : item) })}
        changeEdge={(next) => connect(next, edgeIndex ?? undefined)} remove={remove} test={() => setDialog('test')} openFiles={() => setDialog('files')} />
    </div>
    <div className="forge-footer">
      <span>{graph.nodes.length} nodes · {graph.edges.length} connections</span>
      {!issues.length && <span><Check size={14} /> No local validation issues</span>}
      {issues.length > 0 && <details><summary>{issues.length} validation {issues.length === 1 ? 'issue' : 'issues'}</summary>
        <ul>{issues.map((issue, index) => <li key={index}><button onClick={() => { setEdgeIndex(null); setSelected(issue.nodes.filter((key) => graph.nodes.some((item) => item.id === key)).slice(0, 1)) }}>{issue.message}</button></li>)}</ul>
      </details>}
    </div>
    {dialog === 'versions' && <VersionsDialog {...common} writable={writable} restore={restore} />}
    {dialog === 'run' && latestVersion && <RunDialog {...common} latest={latestVersion} started={setRunId} />}
    {dialog === 'schemas' && <SchemaDialog {...{ graph, close, writable }} apply={commit} />}
    {dialog === 'files' && <FilesDialog {...{ workspace, close, writable }} />}
    {dialog === 'test' && node && <TestDialog {...common} node={node} />}
    {dialog === 'triggers' && <TriggersDialog {...common} latest={latestVersion} writable={writable} />}
    {dialog === 'help' && <Modal title="Canvas shortcuts" onClose={close}><div className="forge-dialog">
      <p>Hold Shift and drag to select an area. Hold Ctrl or Command to select individual nodes. Drag from an output to a node’s input to connect them.</p>
      <p>Use Add connection in the node inspector to connect nodes with the keyboard.</p>
      <p>Ctrl or Command with A selects all, C copies, V pastes, D duplicates, S saves, and Z undoes. Add Shift to Z to redo. Delete removes the selection.</p>
      <p>Select a connection to edit its output or drag its endpoint to reconnect it.</p>
    </div></Modal>}
    {dialog === 'import' && imported && <Modal title="Import workflow JSON" onClose={close}><div className="forge-dialog">
      <p>Replace the draft with {imported.nodes.length} imported nodes? You can undo the import.</p>
      <button className="button primary" onClick={() => { restore(imported); close() }}>Replace draft</button>
    </div></Modal>}
    {dialog === 'reload' && <Modal title="Reload shared draft?" onClose={close}><div className="forge-dialog">
      <p>Reloading discards local edits. Export JSON to keep a copy before reloading.</p>
      <button className="button primary" disabled={busy} onClick={() => void act(async () => {
        const latestDraft = await builderApi.draft(workspace, id)
        cache.setQueryData(['forge-draft', workspace, id], latestDraft)
        conflict.current = false; setHasConflict(false); revision.current = latestDraft.revision; saved.current = latestDraft.graph
        history.current = { past: [], future: [] }; show(latestDraft.graph); setSelected([]); setEdgeIndex(null)
        setSaveStatus('saved'); close()
      })}>Discard local edits and reload</button>
    </div></Modal>}
  </section>
}
