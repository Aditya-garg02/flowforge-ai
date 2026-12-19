import '@fontsource-variable/inter'
import './styles.css'
import { QueryClientProvider, useQuery } from '@tanstack/react-query'
import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthPage } from './auth'
import { ErrorPanel, Loading, Missing, Toasts } from './components'
import { ExecutionPage } from './executions'
import { ExecutionHistoryPage, QueuesPage, WorkersPage } from './operations'
import { LabPage } from './lab'
import { Shell } from './shell'
import { identityOptions, queryClient, useLayout } from './state'
import { WorkflowPage, WorkflowsPage } from './workflows'

const DashboardPage = lazy(() => import('./dashboard'))
const BuilderPage = lazy(() => import('./builder/page'))
const WorkflowStudio = lazy(() => import('./ai-studio').then((module) => ({ default: module.WorkflowStudio })))
const AgentStudio = lazy(() => import('./ai-studio').then((module) => ({ default: module.AgentStudio })))
const Platform = lazy(() => import('./platform'))

function App() {
  const identity = useQuery(identityOptions)
  if (identity.isPending) return <main className="boot"><Loading label="Checking session" /></main>
  if (identity.isError) return <main className="boot"><ErrorPanel error={identity.error} retry={() => void identity.refetch()} /></main>
  return <>
    {identity.data ? <Routes>
      <Route element={<Shell key={identity.data.user.id} identity={identity.data} />}>
        <Route index element={<Suspense fallback={<Loading label="Loading dashboard" />}><DashboardPage /></Suspense>} />
        <Route path="workflows" element={<WorkflowsPage />} />
        <Route path="workflows/:id" element={<WorkflowPage />} />
        <Route path="workflows/:id/builder" element={<Suspense fallback={<Loading label="Loading workflow builder" />}><BuilderPage /></Suspense>} />
        <Route path="executions/:id" element={<ExecutionPage />} />
        <Route path="executions" element={<ExecutionHistoryPage />} />
        <Route path="workers" element={<WorkersPage />} />
        <Route path="queues" element={<QueuesPage />} />
        <Route path="lab" element={<LabPage />} />
        <Route path="studio" element={<Suspense fallback={<Loading label="Loading AI Workflow Studio" />}><WorkflowStudio /></Suspense>} />
        <Route path="agents" element={<Suspense fallback={<Loading label="Loading Agent Studio" />}><AgentStudio /></Suspense>} />
        <Route path="integrations" element={<Suspense fallback={<Loading />}><Platform page="integrations" /></Suspense>} />
        <Route path="templates" element={<Suspense fallback={<Loading />}><Platform page="templates" /></Suspense>} />
        <Route path="team" element={<Suspense fallback={<Loading />}><Platform page="team" /></Suspense>} />
        <Route path="developer" element={<Suspense fallback={<Loading />}><Platform page="developer" /></Suspense>} />
        <Route path="login" element={<Navigate to="/" replace />} />
        <Route path="register" element={<Navigate to="/" replace />} />
        <Route path="*" element={<Missing />} />
      </Route>
    </Routes> : <Routes>
      <Route path="login" element={<AuthPage key="login" register={false} />} />
      <Route path="register" element={<AuthPage key="register" register />} />
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>}
    <Toasts />
  </>
}

function applyTheme(theme: string) {
  document.documentElement.dataset.theme = theme
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'light' ? '#f3f2f8' : '#111118')
}
applyTheme(useLayout.getState().theme)
useLayout.subscribe((state, previous) => {
  if (state.theme !== previous.theme) applyTheme(state.theme)
})

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={queryClient}><BrowserRouter><App /></BrowserRouter></QueryClientProvider></StrictMode>,
)
