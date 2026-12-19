import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight, Bot, ChevronRight, Code2, Command, FlaskConical, History, Layers, LayoutDashboard, LogOut, Menu, Plug, Server, Sparkles, Users, LibraryBig,
  PanelLeftClose, PanelLeftOpen, Plus, Search, Workflow as WorkflowIcon, X,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate, useOutletContext } from 'react-router-dom'
import { api } from './api'
import type { Identity, Workspace } from './api'
import { Alert, Brand, Modal, ThemeToggle } from './components'
import { identityKey, useLayout } from './state'

const navigation = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/workflows', label: 'Workflows', icon: WorkflowIcon },
  { to: '/executions', label: 'Execution history', icon: History },
  { to: '/workers', label: 'Workers', icon: Server },
  { to: '/queues', label: 'Task queues', icon: Layers },
  { to: '/studio', label: 'AI Workflow Studio', icon: Sparkles },
  { to: '/agents', label: 'Agent Studio', icon: Bot },
  { to: '/integrations', label: 'Integration Centre', icon: Plug },
  { to: '/templates', label: 'Templates', icon: LibraryBig },
  { to: '/team', label: 'Workspaces', icon: Users },
  { to: '/developer', label: 'Developer Centre', icon: Code2 },
  { to: '/lab', label: 'Systems Lab', icon: FlaskConical },
]

export const useWorkspace = () => useOutletContext<Workspace>()
export const canEdit = (workspace: Workspace) => ['owner', 'admin', 'editor'].includes(workspace.role)
export const canOperate = (workspace: Workspace) => canEdit(workspace) || workspace.role === 'operator'
export const canAdminister = (workspace: Workspace) => workspace.role === 'owner' || workspace.role === 'admin'

export function Shell({ identity }: { identity: Identity }) {
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const collapsed = useLayout((state) => state.collapsed)
  const toggle = useLayout((state) => state.toggle)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [commandOpen, setCommandOpen] = useState(false)
  const savedWorkspace = useLayout((state) => state.workspace)
  const setWorkspace = useLayout((state) => state.setWorkspace)
  const workspaceId = savedWorkspace?.user === identity.user.id ? savedWorkspace.id : undefined
  const workspace = identity.workspaces.find((item) => item.id === workspaceId) ?? identity.workspaces[0]
  const sections = navigation.filter((item) => item.to !== '/lab' || (workspace && canAdminister(workspace)))
  const section = navigation.find((item) => location.pathname === item.to || location.pathname.startsWith(`${item.to}/`))
  const signOut = useMutation({
    mutationFn: api.signOut,
    onSuccess: async () => {
      await queryClient.cancelQueries()
      queryClient.setQueryData(identityKey, null)
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] === 'workspace' })
      navigate('/login', { replace: true })
    },
  })

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('dialog[open]')) return
        event.preventDefault()
        setCommandOpen(true)
      }
      if (event.key === 'Escape') setMobileOpen(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  const initials = identity.user.display_name.trim().split(/\s+/).slice(0, 2)
    .map((part) => Array.from(part)[0]?.toUpperCase()).join('')

  return (
    <div className={`shell${collapsed ? ' sidebar-collapsed' : ''}${mobileOpen ? ' mobile-open' : ''}`}>
      <a href="#main-content" className="skip-link">Skip to content</a>
      {mobileOpen && <button className="side-scrim" onClick={() => setMobileOpen(false)} aria-label="Close navigation" />}
      <aside className="sidebar" aria-label="Workspace sidebar" id="workspace-sidebar">
        <div className="sidebar-brand">
          <Link to="/" aria-label="FlowForge AI overview" onClick={() => setMobileOpen(false)}><Brand /></Link>
          <button className="icon-button mobile-close" aria-label="Close navigation" onClick={() => setMobileOpen(false)}><X size={20} /></button>
        </div>
        {workspace && <div className="workspace-label">
          <span className="workspace-mark" aria-hidden>{workspace.name[0]?.toUpperCase()}</span>
          {identity.workspaces.length > 1 ? (
            <select aria-label="Active workspace" value={workspace.id} onChange={(event) => {
              if (event.target.value !== workspace.id) {
                setWorkspace(identity.user.id, event.target.value); setMobileOpen(false); navigate('/')
              }
            }}>
              {identity.workspaces.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          ) : <span className="workspace-name" title={workspace.name}>{workspace.name}</span>}
        </div>}
        {workspace && <nav className="navigation" aria-label="Workspace navigation">
          <p className="nav-heading">Workspace</p>
          {sections.map(({ to, label, icon: Icon }) => (
            <NavLink to={to} end={to === '/'} key={to} title={label} aria-label={label} onClick={() => setMobileOpen(false)}>
              <Icon size={18} aria-hidden /><span>{label}</span>
            </NavLink>
          ))}
        </nav>}
        <div className="sidebar-bottom">
          {signOut.error && <Alert error={signOut.error} />}
          <div className="profile">
            <span className="avatar" aria-hidden>{initials}</span>
            <span className="profile-text"><strong title={identity.user.display_name}>{identity.user.display_name}</strong>
              <small title={identity.user.email}>{identity.user.email}</small></span>
            <button className="icon-button" onClick={() => signOut.mutate()} disabled={signOut.isPending} aria-label="Sign out" title="Sign out">
              <LogOut size={17} aria-hidden />
            </button>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <button className="icon-button sidebar-toggle" onClick={toggle} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-expanded={!collapsed} aria-controls="workspace-sidebar">
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <button className="icon-button mobile-toggle" onClick={() => setMobileOpen((value) => !value)} aria-label="Open navigation" aria-expanded={mobileOpen} aria-controls="workspace-sidebar"><Menu size={19} /></button>
          <span className="topbar-divider" />
          <div className="breadcrumb"><span>Workspace</span><ChevronRight size={14} aria-hidden /><strong>{section?.label ?? 'Overview'}</strong></div>
          {workspace && <button className="command-button" onClick={() => setCommandOpen(true)} aria-label="Open command palette" aria-keyshortcuts="Control+K Meta+K">
            <Search size={17} aria-hidden /><span>Search commands</span><kbd><Command size={11} /> K</kbd>
          </button>}
          <ThemeToggle />
        </header>
        <main id="main-content" className="page" tabIndex={-1}>
          {workspace ? <Outlet key={workspace.id} context={workspace} /> : (
            <section className="panel empty"><h1>No workspace access</h1><p>Your account has no workspace memberships.</p></section>
          )}
        </main>
      </div>
      {commandOpen && workspace && <CommandPalette sections={sections} newWorkflow={canEdit(workspace)} onClose={() => setCommandOpen(false)} />}
    </div>
  )
}

function CommandPalette({ sections, newWorkflow, onClose }: { sections: typeof navigation; newWorkflow: boolean; onClose: () => void }) {
  const navigate = useNavigate()
  const [filter, setFilter] = useState('')
  const available = newWorkflow ? [...sections, { to: '/workflows?new=1', label: 'New workflow', icon: Plus }] : sections
  const results = available.filter((item) => item.label.toLowerCase().includes(filter.trim().toLowerCase()))
  function select(to: string) { onClose(); navigate(to) }
  return (
    <Modal title="Commands" onClose={onClose}>
      <label className="search-field"><Search size={18} aria-hidden />
        <input aria-label="Filter commands" placeholder="Type a command…" value={filter} autoFocus
          onChange={(event) => setFilter(event.target.value)} onKeyDown={(event) => {
            if (event.key === 'Enter' && results[0]) select(results[0].to)
          }} />
      </label>
      <div className="command-results">
        {results.map(({ to, label, icon: Icon }) => <button key={to} onClick={() => select(to)}>
          <Icon size={18} aria-hidden /><span>{label}</span><ArrowRight size={16} aria-hidden />
        </button>)}
        {results.length === 0 && <p className="muted command-empty">No matching commands.</p>}
      </div>
    </Modal>
  )
}
