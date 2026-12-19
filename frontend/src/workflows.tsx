import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ArrowUpRight, ChevronLeft, ChevronRight, Plus, Search, Trash2, Workflow as WorkflowIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, ApiError } from './api'
import type { Workflow, WorkflowInput, Workspace } from './api'
import { Alert, ErrorPanel, formatDateTime, Loading, Missing, Modal } from './components'
import { WorkflowExecution } from './executions'
import { canEdit, useWorkspace } from './shell'
import { useToasts, workspaceKey } from './state'

export function WorkflowsPage() {
  const workspace = useWorkspace()
  const [params, setParams] = useSearchParams()
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const showCreate = canEdit(workspace) && params.get('new') === '1'

  useEffect(() => {
    const timer = window.setTimeout(() => { setFilter(search.trim()); setOffset(0) }, 220)
    return () => window.clearTimeout(timer)
  }, [search])

  const workflows = useQuery({
    queryKey: [...workspaceKey(workspace.id), 'workflows', filter, offset],
    queryFn: ({ signal }) => api.workflows(workspace.id, filter, offset, signal),
  })
  const pagination = workflows.data

  function setCreate(open: boolean) {
    const next = new URLSearchParams(params)
    if (open) next.set('new', '1')
    else next.delete('new')
    setParams(next, { replace: !open })
  }

  return <>
    <header className="page-header">
      <div><h1>Workflows</h1><p>Create and manage workflow drafts in your workspace.</p></div>
      {canEdit(workspace) && <button className="button primary" onClick={() => setCreate(true)}><Plus size={17} aria-hidden /> New workflow</button>}
    </header>
    <section className="panel workflow-panel" aria-label="Workflow drafts">
      <div className="workflow-toolbar">
        <label className="search-field"><Search size={17} aria-hidden />
          <input type="search" aria-label="Search workflows" placeholder="Search workflows…" value={search} maxLength={100}
            onChange={(event) => setSearch(event.target.value)} />
        </label>
        {pagination && <p className="muted">{pagination.total} {pagination.total === 1 ? 'workflow' : 'workflows'}</p>}
      </div>
      {workflows.isPending && <Loading label="Loading workflows" />}
      {workflows.isError && <ErrorPanel error={workflows.error} retry={() => void workflows.refetch()} />}
      {pagination && (pagination.items.length ? <div className="table-scroll">
        <table>
          <thead><tr><th scope="col">Name</th><th scope="col">Updated</th><th scope="col">Status</th></tr></thead>
          <tbody>{pagination.items.map((workflow) => <tr key={workflow.id}>
            <th scope="row"><Link className="workflow-name" to={`/workflows/${workflow.id}`}>
              <span className="event-icon"><WorkflowIcon size={17} aria-hidden /></span>
              <span><strong>{workflow.name}</strong>{workflow.description && <small>{workflow.description}</small>}</span>
              <ArrowUpRight size={15} aria-hidden className="row-arrow" />
            </Link></th>
            <td><time dateTime={workflow.updated_at}>{formatDateTime(workflow.updated_at)}</time></td>
            <td><DraftBadge /></td>
          </tr>)}</tbody>
        </table>
      </div> : <div className="empty workflow-empty">
        <span className="empty-icon">{filter ? <Search size={24} aria-hidden /> : <WorkflowIcon size={24} aria-hidden />}</span>
        <h2>{filter ? 'No matching workflows' : 'No workflows yet'}</h2>
        <p>{filter ? 'Try a different name or description.' : 'Workflow drafts in this workspace will appear here.'}</p>
        {filter ? <button className="button secondary" onClick={() => setSearch('')}>Clear search</button> :
          canEdit(workspace) && <button className="button secondary" onClick={() => setCreate(true)}><Plus size={16} aria-hidden /> Create a workflow</button>}
      </div>)}
      {pagination && (offset > 0 || pagination.total > pagination.limit) && <footer className="pagination">
        <p>{pagination.items.length ? `${offset + 1}–${offset + pagination.items.length} of ${pagination.total}` : `${pagination.total} results`}</p>
        <button className="icon-button" aria-label="Previous page" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - pagination.limit))}><ChevronLeft size={19} /></button>
        <button className="icon-button" aria-label="Next page" disabled={offset + pagination.limit >= pagination.total} onClick={() => setOffset(offset + pagination.limit)}><ChevronRight size={19} /></button>
      </footer>}
    </section>
    {showCreate && <CreateWorkflow workspace={workspace} onClose={() => setCreate(false)} />}
  </>
}

function CreateWorkflow({ workspace, onClose }: { workspace: Workspace; onClose: () => void }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const toast = useToasts((state) => state.show)
  const create = useMutation({
    mutationFn: (payload: WorkflowInput) => api.createWorkflow(workspace.id, payload),
    onSuccess: (workflow) => {
      void queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
      toast('Workflow created')
      navigate(`/workflows/${workflow.id}`, { replace: true })
    },
  })
  return <Modal title="New workflow" onClose={() => { if (!create.isPending) onClose() }}>
    <WorkflowForm action="Create workflow" pending={create.isPending} error={create.error}
      onSubmit={(fields) => create.mutate(fields)} onCancel={onClose} />
  </Modal>
}

function DraftBadge() { return <span className="badge"><span aria-hidden /> Draft</span> }

export function WorkflowPage() {
  const { id = '' } = useParams()
  const workspace = useWorkspace()
  const workflow = useQuery({
    queryKey: [...workspaceKey(workspace.id), 'workflow', id],
    queryFn: ({ signal }) => api.workflow(workspace.id, id, signal),
  })
  if (workflow.isPending) return <Loading label="Loading workflow" />
  if (workflow.isError) {
    if (workflow.error instanceof ApiError && [404, 422].includes(workflow.error.status)) return <Missing title="Workflow not found" />
    return <ErrorPanel error={workflow.error} retry={() => void workflow.refetch()} />
  }
  return <WorkflowDetails key={workflow.data.id} workflow={workflow.data} workspace={workspace} />
}

function WorkflowDetails({ workflow, workspace }: { workflow: Workflow; workspace: Workspace }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const toast = useToasts((state) => state.show)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const update = useMutation({
    mutationFn: (payload: WorkflowInput) => api.updateWorkflow(workspace.id, workflow.id, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData([...workspaceKey(workspace.id), 'workflow', workflow.id], updated)
      void queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) })
      toast('Workflow saved')
    },
  })
  const remove = useMutation({
    mutationFn: () => api.deleteWorkflow(workspace.id, workflow.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id), refetchType: 'none' })
      toast('Workflow deleted')
      navigate('/workflows', { replace: true })
    },
  })
  return <>
    <Link className="back-link" to="/workflows"><ArrowLeft size={16} aria-hidden /> All workflows</Link>
    <header className="page-header details-header">
      <div><h1>{workflow.name}</h1><p>Updated <time dateTime={workflow.updated_at}>{formatDateTime(workflow.updated_at)}</time></p></div>
      <DraftBadge />
      <Link className="button primary" to={`/workflows/${workflow.id}/builder`}>Open builder</Link>
    </header>
    <section className="panel details-panel" aria-labelledby="details-title">
      <div className="panel-header"><div><h2 id="details-title">Workflow details</h2><p>Name and description for this draft.</p></div></div>
      <WorkflowForm key={workflow.updated_at} initial={workflow} action="Save changes" pending={update.isPending}
        error={update.error} readOnly={!canEdit(workspace)} onSubmit={(fields) => update.mutate(fields)} />
    </section>
    <WorkflowExecution workflowId={workflow.id} />
    {canEdit(workspace) && <section className="panel delete-panel" aria-labelledby="delete-title">
      <div><h2 id="delete-title">Delete workflow</h2><p>Remove this draft from the workspace.</p></div>
      <button className="button danger-outline" onClick={() => { remove.reset(); setConfirmDelete(true) }}><Trash2 size={16} aria-hidden /> Delete workflow</button>
    </section>}
    {confirmDelete && <Modal title="Delete workflow?" onClose={() => { if (!remove.isPending) setConfirmDelete(false) }}>
      <p className="delete-message"><strong>{workflow.name}</strong> will be removed from your workflow list.</p>
      {remove.error && <Alert error={remove.error} />}
      <div className="form-actions"><button className="button secondary" onClick={() => setConfirmDelete(false)} disabled={remove.isPending}>Cancel</button>
        <button className="button danger" onClick={() => remove.mutate()} disabled={remove.isPending}>{remove.isPending ? 'Deleting…' : 'Delete workflow'}</button></div>
    </Modal>}
  </>
}

function WorkflowForm({ initial, onSubmit, onCancel, pending, error, action, readOnly = false }: {
  initial?: WorkflowInput; onSubmit: (fields: WorkflowInput) => void; onCancel?: () => void;
  pending: boolean; error: Error | null; action: string; readOnly?: boolean;
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (readOnly || pending) return
    const form = new FormData(event.currentTarget)
    onSubmit({ name: String(form.get('name')).trim(), description: String(form.get('description')).trim() })
  }
  return <form className="field-stack workflow-form" onSubmit={submit}>
    <label>Workflow name<input name="name" defaultValue={initial?.name} maxLength={100} placeholder="e.g. Customer onboarding" required readOnly={readOnly} /></label>
    <label>Description <span className="optional">Optional</span><textarea name="description" rows={4} maxLength={2000}
      defaultValue={initial?.description} placeholder="Describe the purpose of this workflow" readOnly={readOnly} /></label>
    {error && <Alert error={error} />}
    {!readOnly && <div className="form-actions">
      {onCancel && <button type="button" className="button secondary" onClick={onCancel} disabled={pending}>Cancel</button>}
      <button type="submit" className="button primary" disabled={pending}>{pending ? 'Saving…' : action}</button>
    </div>}
  </form>
}
