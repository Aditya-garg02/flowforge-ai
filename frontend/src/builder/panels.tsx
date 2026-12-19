import { useQuery } from '@tanstack/react-query'
import { Boxes, FileUp, FlaskConical, Link2, Search, Trash2 } from 'lucide-react'
import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert } from '../components'
import type { Json, Task } from '../execution-api'
import { platformApi } from '../platform-api'
import { workspaceKey } from '../state'
import { builderApi, fileUrl } from './api'
import { categories, CategoryIcon, nodeDragType } from './canvas'
import { handles, sourceHandle } from './model'
import type { EdgeSpec, Issue, NodeKind, NodeSpec, Schema } from './model'

export function Palette({ kinds, writable, add }: { kinds: NodeKind[]; writable: boolean; add: (type: string) => void }) {
  const [filter, setFilter] = useState('')
  const search = filter.trim().toLowerCase()
  const groups = categories.map((category) => ({
    category, nodes: kinds.filter((kind) => kind.category === category
      && [kind.label, kind.type, kind.category, kind.description].some((text) => text.toLowerCase().includes(search))),
  })).filter((group) => group.nodes.length)
  return <aside className="forge-panel forge-library" aria-label="Node library">
    <header><Boxes size={16} /><h2>Node library</h2></header>
    <label className="forge-search"><Search size={15} /><input aria-label="Search nodes" placeholder="Search nodes" value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
    <div className="forge-panel-scroll">
      {groups.map(({ category, nodes }) => <section key={category}>
        <h3>{category}</h3>
        {nodes.map((kind) => {
          return <button type="button" className="forge-palette-node" key={kind.type} disabled={!writable || !kind.enabled}
            title={kind.description} draggable={writable && kind.enabled}
            onDragStart={(event) => { event.dataTransfer.setData(nodeDragType, kind.type); event.dataTransfer.effectAllowed = 'copy' }}
            onClick={() => add(kind.type)}><CategoryIcon category={kind.category} size={15} /><span>{kind.label}</span>{!kind.enabled && <small>Phase 6</small>}</button>
        })}
      </section>)}
      {!groups.length && <p className="forge-muted">No matching nodes.</p>}
    </div>
  </aside>
}

const fieldName = (field: string) => field.replaceAll('_', ' ').replace(/^./, (letter) => letter.toUpperCase())

function JsonField({ value, update, disabled, name }: { value?: Json; update: (value?: Json) => void; disabled: boolean; name: string }) {
  const formatted = value === undefined ? '' : JSON.stringify(value, null, 2)
  const [edit, setEdit] = useState<{ baseline: string; raw: string }>()
  const raw = edit?.baseline === formatted ? edit.raw : formatted
  let invalid = false
  if (raw.trim()) { try { JSON.parse(raw) } catch { invalid = true } }
  return <><textarea rows={3} aria-label={name} aria-invalid={invalid} spellCheck={false} value={raw} disabled={disabled}
    onChange={(event) => {
      const text = event.target.value
      if (!text.trim()) { update(); setEdit({ baseline: '', raw: text }); return }
      try {
        const next = JSON.parse(text) as Json
        update(next); setEdit({ baseline: JSON.stringify(next, null, 2), raw: text })
      } catch { setEdit({ baseline: formatted, raw: text }) }
    }} />
    {invalid && <small className="forge-error">Enter valid JSON. The last valid value is saved.</small>}</>
}

function Field({ name, schema: supplied, value, required, disabled, update, workspace, openFiles }: {
  name: string; schema: Schema; value?: Json; required: boolean; disabled: boolean; update: (value?: Json) => void;
  workspace: string; openFiles: () => void;
}) {
  const label = fieldName(name)
  const nullable = supplied.anyOf?.filter((entry) => entry.type !== 'null')
  const schema = nullable?.length === 1 && nullable.length < (supplied.anyOf?.length ?? 0)
    ? { ...supplied, ...nullable[0], anyOf: undefined } : supplied
  const current = value ?? schema.default
  if (schema.format === 'workspace-file') return <FileField {...{ label, value, disabled, update, workspace, openFiles }} />
  if (schema.format === 'credential-reference') return <CredentialField {...{ label, value, disabled, required, update, workspace }} />
  let control: ReactNode
  if (schema.enum) {
    const index = schema.enum.findIndex((entry) => entry === current)
    control = <select aria-label={label} disabled={disabled} value={index < 0 ? '' : index}
      onChange={(event) => update(event.target.value === '' ? undefined : schema.enum![Number(event.target.value)])}>
      <option value="">Select…</option>{schema.enum.map((entry, i) => <option key={i} value={i}>{String(entry)}</option>)}
    </select>
  } else if (schema.type === 'boolean') {
    control = <input aria-label={label} type="checkbox" checked={current === true} disabled={disabled} onChange={(event) => update(event.target.checked)} />
  } else if (schema.type === 'integer' || schema.type === 'number') {
    control = <input aria-label={label} type="number" min={schema.minimum} max={schema.maximum} step={schema.type === 'integer' ? 1 : 'any'}
      value={typeof current === 'number' ? current : ''} disabled={disabled}
      onChange={(event) => update(event.target.value === '' ? undefined : event.target.valueAsNumber)} />
  } else if (schema.type === 'string') {
    control = <input aria-label={label} value={typeof current === 'string' ? current : ''} disabled={disabled} maxLength={schema.maxLength}
      onChange={(event) => update(event.target.value || undefined)} />
  } else {
    control = <JsonField name={label} value={current} update={update} disabled={disabled} />
  }
  return <label className="forge-field"><span>{label}{required && ' *'}</span>{control}{schema.description && <small>{schema.description}</small>}</label>
}

function CredentialField({ label, value, disabled, required, update, workspace }: {
  label: string; value?: Json; disabled: boolean; required: boolean; update: (value?: Json) => void; workspace: string
}) {
  const id = useId()
  const items = useQuery({ queryKey: [...workspaceKey(workspace), 'connections'],
    queryFn: ({ signal }) => platformApi.connections(workspace, signal) })
  return <label className="forge-field"><span>{label}{required && ' *'}</span>
    <input aria-label={label} list={id} autoComplete="off" disabled={disabled} value={typeof value === 'string' ? value : ''}
      onChange={(event) => update(event.target.value || undefined)} />
    <datalist id={id}>{items.data?.connections.filter((item) => item.configured).map((item) =>
      <option key={item.id} value={item.alias}>{item.kind}</option>)}</datalist>
    <small>Use an alias from the Integration Centre or a deployment alias.</small>
  </label>
}

function FileField({ label, value, disabled, update, workspace, openFiles }: {
  label: string; value?: Json; disabled: boolean; update: (value?: Json) => void; workspace: string; openFiles: () => void;
}) {
  const files = useQuery({ queryKey: ['forge-files', workspace], queryFn: ({ signal }) => builderApi.files(workspace, signal) })
  return <div className="forge-field"><label><span>{label} *</span><select aria-label={label} value={typeof value === 'string' ? value : ''}
    onChange={(event) => update(event.target.value || undefined)} disabled={disabled}>
    <option value="">Choose a file…</option>
    {typeof value === 'string' && !files.data?.some((file) => file.id === value) && <option value={value}>{value}</option>}
    {files.data?.map((file) => <option key={file.id} value={file.id}>{file.name}</option>)}
  </select></label>
  {files.isError && <small className="forge-error">File list unavailable.</small>}
  <button type="button" className="button secondary small" disabled={disabled} onClick={openFiles}><FileUp size={15} /> Manage files</button></div>
}

function FileLinks({ value, workspace }: { value: Json; workspace: string }) {
  const files = new Map<string, string>()
  function visit(item: Json) {
    if (Array.isArray(item)) { item.forEach(visit); return }
    if (!item || typeof item !== 'object') return
    if (typeof item.file_id === 'string' && /^[a-f0-9-]{36}$/i.test(item.file_id) && typeof item.name === 'string') files.set(item.file_id, item.name)
    Object.values(item).forEach(visit)
  }
  visit(value)
  return <>{[...files].map(([id, name]) => <a key={id} className="back-link" href={fileUrl(workspace, id)}>Download {name}</a>)}</>
}

function ConnectForm({ node, kind, targets, add }: { node: NodeSpec; kind: NodeKind; targets: NodeSpec[]; add: (edge: EdgeSpec) => void }) {
  const [handle, setHandle] = useState('')
  const [targetId, setTargetId] = useState('')
  const ports = handles(node, kind)
  const port = ports.find((item) => item.id === handle) ?? ports[0]
  const target = targets.find((item) => item.id === targetId)
  return <details className="forge-detail"><summary>Add connection</summary>
    <form onSubmit={(event) => {
      event.preventDefault()
      if (target && port) add({ source: node.id, target: target.id, port: port.port, when: port.when })
    }}>
      <label className="forge-field"><span>Output or branch</span><select value={port?.id ?? ''} onChange={(event) => setHandle(event.target.value)}>
        {ports.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      <label className="forge-field"><span>Target node</span><select value={target?.id ?? ''} onChange={(event) => setTargetId(event.target.value)}>
        <option value="">Select a node</option>
        {targets.map((item) => <option key={item.id} value={item.id}>{item.label || item.type} · {item.id}</option>)}
      </select></label>
      <button className="button secondary small" disabled={!target || !port}>Connect</button>
    </form>
  </details>
}

export function Inspector({ node, kind, edge, source, sourceKind, count, issues, task, taskError, taskLoading, workspace, writable, change, changeEdge, addEdge, targets, remove, test, openFiles }: {
  node?: NodeSpec; kind?: NodeKind; edge?: EdgeSpec; source?: NodeSpec; sourceKind?: NodeKind; count: number; issues: Issue[];
  task?: Task; taskError?: Error | null; taskLoading: boolean; workspace: string; writable: boolean;
  change: (node: NodeSpec) => void; changeEdge: (edge: EdgeSpec) => void; addEdge: (edge: EdgeSpec) => void; targets: NodeSpec[];
  remove: () => void; test: () => void; openFiles: () => void;
}) {
  const options = source ? handles(source, sourceKind) : []
  return <aside className="forge-panel forge-inspector" aria-label="Inspector">
    <header><CategoryIcon category={kind?.category} size={16} /><h2>Inspector</h2></header>
    <div className="forge-panel-scroll">
      {edge && <><div className="forge-item-head"><Link2 size={17} /><h3>Connection</h3></div>
        <p className="forge-muted">{edge.source} → {edge.target}</p>
        <label className="forge-field"><span>Source output</span><select disabled={!writable} value={sourceHandle(edge)} onChange={(event) => {
          const port = options.find((option) => option.id === event.target.value)
          if (port) changeEdge({ ...edge, port: sourceKind?.branch_mode ? edge.port : port.port, when: port.when })
        }}>{!options.some((option) => option.id === sourceHandle(edge)) && <option value={sourceHandle(edge)}>Unavailable output</option>}
          {options.map((option) => <option value={option.id} key={option.id}>{option.label}</option>)}</select></label>
        {sourceKind?.branch_mode && <label className="forge-field"><span>Branch payload</span>
          <select disabled={!writable} value={edge.port} onChange={(event) => changeEdge({ ...edge, port: event.target.value })}>
            {Object.keys(sourceKind.outputs.properties ?? {}).map((port) => <option value={port} key={port}>{port}</option>)}
          </select>
        </label>}
        <button className="button danger-outline small" onClick={remove} disabled={!writable}><Trash2 size={15} /> Remove connection</button>
      </>}
      {!edge && !node && <div className="forge-inspector-empty">
        <p>{count > 1 ? `${count} nodes selected` : 'Select a node or connection to inspect it.'}</p>
        {count > 1 && writable && <button className="button danger-outline small" onClick={remove}><Trash2 size={15} /> Remove selected</button>}
      </div>}
      {!edge && node && <div key={node.id}>
        <div className="forge-item-head"><span className="forge-type-icon"><CategoryIcon category={kind?.category} size={16} /></span><div><h3>{kind?.label ?? node.type}</h3><code>{node.id}</code></div></div>
        {kind && <p className="forge-muted">{kind.description}</p>}
        {issues.filter((issue) => issue.nodes.includes(node.id)).map((issue, index) => <p role="alert" className="forge-issue" key={index}>{issue.message}</p>)}
        <label className="forge-field"><span>Label</span><input value={node.label ?? ''} maxLength={64} placeholder={kind?.label} disabled={!writable}
          onChange={(event) => change({ ...node, label: event.target.value || undefined })} /></label>
        {Object.entries(kind?.config.properties ?? {}).map(([name, schema]) => <Field key={name} {...{ name, schema, workspace, openFiles }}
          value={node.config[name]} required={kind?.config.required?.includes(name) ?? false} disabled={!writable} update={(value) => {
            const config = { ...node.config }
            if (value === undefined) delete config[name]
            else config[name] = value
            change({ ...node, config })
          }} />)}
        {writable && kind && targets.length > 0 && <ConnectForm {...{ node, kind, targets }} add={addEdge} />}
        <details className="forge-detail"><summary>Execution settings</summary>
          {([{ key: 'priority', min: -100, max: 100, defaultValue: 0 }, { key: 'timeout_seconds', min: 0.001, max: 120, defaultValue: 30 },
            { key: 'retries', min: 0, max: 3, defaultValue: 0 }] as const).map(({ key, min, max, defaultValue }) =>
            <label key={key} className="forge-field"><span>{fieldName(key)}</span><input type="number" min={min} max={max}
              step={key === 'timeout_seconds' ? 'any' : 1} placeholder={String(defaultValue)} value={node[key] ?? ''} disabled={!writable}
              onChange={(event) => change({ ...node, [key]: event.target.value === '' ? undefined : event.target.valueAsNumber })} /></label>)}
        </details>
        <div className="forge-actions">
          <button className="button secondary small" disabled={!writable || !kind?.testable} onClick={test}
            title={kind?.testable ? 'Run the node with sample data' : 'Testing is available for local nodes without external effects'}>
            <FlaskConical size={15} /> Test node</button>
          <button className="icon-button" disabled={!writable} onClick={remove} title="Remove node" aria-label="Remove node"><Trash2 size={16} /></button>
        </div>
        {taskLoading && <p role="status" className="forge-muted">Loading node execution…</p>}
        {taskError && <Alert error={taskError} />}
        {task && <div className="forge-task">
          <h3>Node execution <span className={`status-${task.status}`}>{task.status}</span></h3>
          {task.error && <p className="forge-issue">{task.error.message}</p>}
          <h4>Inputs</h4><pre data-testid="node-inputs">{JSON.stringify(task.input_values, null, 2) ?? 'Waiting for inputs'}</pre>
          <h4>Output</h4><pre data-testid="node-output">{JSON.stringify(task.output_data, null, 2) ?? 'Waiting for output'}</pre>
          {task.output_data && <FileLinks value={task.output_data} workspace={workspace} />}
          {task.logs.length > 0 && <details className="forge-detail"><summary>Logs</summary>
            <ul>{task.logs.map((log) => <li key={log.id}>{log.level} · {log.message}</li>)}</ul></details>}
        </div>}
      </div>}
    </div>
  </aside>
}
