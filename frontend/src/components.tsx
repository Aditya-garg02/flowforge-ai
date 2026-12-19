import { AlertCircle, Check, CircleHelp, Moon, Route, Sun, X } from 'lucide-react'
import { useEffect, useId, useRef } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from './api'
import { useLayout, useToasts } from './state'

export function Brand() {
  return (
    <span className="brand">
      <span className="brand-mark"><Route size={20} strokeWidth={2.3} aria-hidden /></span>
      <span className="brand-text">FlowForge <span>AI</span></span>
    </span>
  )
}

export function ThemeToggle() {
  const theme = useLayout((state) => state.theme)
  const toggle = useLayout((state) => state.toggleTheme)
  const label = theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'
  const Icon = theme === 'dark' ? Sun : Moon
  return <button className="icon-button theme-toggle" type="button" onClick={toggle} aria-label={label} title={label}>
    <Icon size={18} aria-hidden />
  </button>
}

export function Alert({ error }: { error: Error }) {
  const fields = error instanceof ApiError ? error.fields : []
  return (
    <div className="alert" role="alert">
      <AlertCircle size={17} aria-hidden />
      <div>
        <p>{error.message}</p>
        {fields.map((field, index) => (
          <p className="alert-field" key={index}>
            {field.path.length > 1 ? `${String(field.path.at(-1)).replaceAll('_', ' ')} · ` : ''}{field.message}
          </p>
        ))}
        {error instanceof ApiError && error.status >= 500 && error.requestId && (
          <p className="alert-field">Request {error.requestId}</p>
        )}
      </div>
    </div>
  )
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="loading" role="status" aria-label={label}>
      <div className="skeleton sk-title" />
      <div className="skeleton sk-line" />
      <div className="loading-grid"><div className="skeleton" /><div className="skeleton" /><div className="skeleton" /></div>
      <div className="skeleton sk-panel" />
    </div>
  )
}

export function ErrorPanel({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <div className="panel error-panel"><Alert error={error} />
      <button className="button secondary" onClick={retry}>Try again</button>
    </div>
  )
}

export function Missing({ title = 'Page not found' }: { title?: string }) {
  return (
    <div className="panel empty">
      <div className="empty-icon"><CircleHelp size={22} aria-hidden /></div>
      <h1>{title}</h1><Link className="button secondary" to="/workflows">Go to workflows</Link>
    </div>
  )
}

export function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const element = dialog.current
    if (element && !element.open) element.showModal()
    return () => element?.close()
  }, [])
  return (
    <dialog ref={dialog} className="dialog" aria-labelledby={titleId} onCancel={(event) => { event.preventDefault(); onClose() }}>
      <div className="dialog-inner">
        <header className="dialog-header"><h2 id={titleId}>{title}</h2>
          <button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={19} aria-hidden /></button>
        </header>
        {children}
      </div>
    </dialog>
  )
}

export function Toasts() {
  const items = useToasts((state) => state.items)
  const dismiss = useToasts((state) => state.dismiss)
  return (
    <div className="toasts" role="status" aria-live="polite">
      {items.map((item) => <div className="toast" key={item.id}>
        <Check size={18} aria-hidden /><span>{item.message}</span>
        <button className="icon-button" onClick={() => dismiss(item.id)} aria-label="Dismiss notification"><X size={16} aria-hidden /></button>
      </div>)}
    </div>
  )
}

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
export const formatDateTime = (value: string) => dateTime.format(new Date(value))
