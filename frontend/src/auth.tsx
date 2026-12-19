import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Eye, EyeOff, GitBranch, Layers3, Play, Route, Workflow } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from './api'
import { Alert, Brand, ErrorPanel, ThemeToggle } from './components'
import { identityKey } from './state'

export function AuthPage({ register }: { register: boolean }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [showPassword, setShowPassword] = useState(false)
  const registration = useQuery({ queryKey: ['registration'], queryFn: ({ signal }) => api.registration(signal) })
  const closed = register && registration.data?.enabled === false
  const auth = useMutation({
    mutationFn: (form: FormData) => {
      const fields = { email: String(form.get('email')), password: String(form.get('password')) }
      return register ? api.register({ ...fields, display_name: String(form.get('display_name')) }) : api.signIn(fields)
    },
    onSuccess: async (identity) => {
      await queryClient.cancelQueries()
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] === 'workspace' })
      queryClient.setQueryData(identityKey, identity)
      navigate('/', { replace: true })
    },
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    auth.mutate(new FormData(event.currentTarget))
  }

  return (
    <main className="auth-page">
      <div className="auth-main">
        <div className="auth-top"><Link to="/" className="auth-brand" aria-label="FlowForge AI home"><Brand /></Link><ThemeToggle /></div>
        <div className="auth-content">
          <div className="auth-heading">
            <h1>{closed ? 'Registration is closed' : register ? 'Create your account' : 'Welcome back'}</h1>
            <p>{closed ? 'Contact this deployment’s administrator for access.' : register ? 'Get a personal workspace for your workflow drafts.' : 'Sign in to your FlowForge AI workspace.'}</p>
          </div>
          {register && registration.isPending && <p className="muted" role="status">Checking registration availability…</p>}
          {register && registration.error && <ErrorPanel error={registration.error} retry={() => void registration.refetch()} />}
          {(!register || registration.data?.enabled) && <form className="field-stack" onSubmit={submit}>
            {register && <label>Display name<input name="display_name" autoComplete="name" maxLength={100} placeholder="Your name" required /></label>}
            <label>Email address<input name="email" type="email" autoComplete="email" maxLength={254} placeholder="you@example.com" required /></label>
            <div className="field-group">
              <label htmlFor="password">Password</label>
              <div className="password-field">
                <input id="password" name="password" type={showPassword ? 'text' : 'password'}
                  autoComplete={register ? 'new-password' : 'current-password'} maxLength={128}
                  minLength={register ? 12 : 1} aria-describedby={register ? 'password-hint' : undefined} required />
                <button type="button" className="icon-button" aria-label={showPassword ? 'Hide password' : 'Show password'}
                  onClick={() => setShowPassword((value) => !value)}>{showPassword ? <EyeOff size={17} /> : <Eye size={17} />}</button>
              </div>
              {register && <p className="field-hint" id="password-hint">Use at least 12 characters.</p>}
            </div>
            {auth.error && <Alert error={auth.error} />}
            <button type="submit" className="button primary auth-submit" disabled={auth.isPending}>
              {auth.isPending ? (register ? 'Creating account…' : 'Signing in…') : (register ? 'Create account' : 'Sign in')}
              <ArrowRight size={17} aria-hidden />
            </button>
          </form>}
          {(register || registration.data?.enabled) && <p className="auth-switch">{register ? 'Already have an account?' : 'New to FlowForge AI?'}{' '}
            <Link to={register ? '/login' : '/register'}>{register ? 'Sign in' : 'Create an account'}</Link>
          </p>}
        </div>
      </div>
      <aside className="auth-aside">
        <div className="auth-art" aria-hidden="true">
          <span className="art-node art-trigger"><Play size={21} /></span>
          <span className="art-node art-branch"><GitBranch size={20} /></span>
          <span className="art-node art-main"><Workflow size={33} /></span>
          <span className="art-node art-output"><Layers3 size={22} /></span>
          <span className="art-edge art-edge-one" /><span className="art-edge art-edge-two" /><span className="art-edge art-edge-three" />
        </div>
        <div className="auth-copy"><Route size={23} aria-hidden />
          <p>Design. Automate.<br />Orchestrate. Scale.</p>
        </div>
      </aside>
    </main>
  )
}
