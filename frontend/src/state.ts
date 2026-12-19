import { MutationCache, QueryCache, QueryClient, queryOptions } from '@tanstack/react-query'
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { api, ApiError } from './api'

export const identityKey = ['identity'] as const
export const workspaceKey = (id: string) => ['workspace', id] as const
export const identityOptions = queryOptions({
  queryKey: identityKey,
  queryFn: ({ signal }) => api.identity(signal),
  staleTime: 30_000,
})

function expireSession(error: Error) {
  if (error instanceof ApiError && error.code === 'authentication_required') {
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] === 'workspace' })
    queryClient.setQueryData(identityKey, null)
  }
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: expireSession }),
  mutationCache: new MutationCache({ onError: expireSession }),
  defaultOptions: {
    queries: {
      staleTime: 8_000,
      retry: (count, error) => count < 1 && (!(error instanceof ApiError) || error.status >= 500),
    },
  },
})

type Theme = 'dark' | 'light'
type LayoutState = {
  collapsed: boolean
  toggle: () => void
  theme: Theme
  toggleTheme: () => void
  workspace: { user: string; id: string } | null
  setWorkspace: (user: string, id: string) => void
}
export const useLayout = create<LayoutState>()(persist(
  (set) => ({
    collapsed: false,
    toggle: () => set((state) => ({ collapsed: !state.collapsed })),
    theme: 'dark',
    toggleTheme: () => set((state) => ({ theme: state.theme === 'dark' ? 'light' : 'dark' })),
    workspace: null,
    setWorkspace: (user, id) => set({ workspace: { user, id } }),
  }),
  { name: 'flowforge-layout' },
))

type Toast = { id: number; message: string }
type ToastState = { items: Toast[]; show: (message: string) => void; dismiss: (id: number) => void }
let toastId = 0
export const useToasts = create<ToastState>((set, get) => ({
  items: [],
  show: (message) => {
    const id = ++toastId
    set(({ items }) => ({ items: [...items.slice(-2), { id, message }] }))
    window.setTimeout(() => get().dismiss(id), 5000)
  },
  dismiss: (id) => set(({ items }) => ({ items: items.filter((item) => item.id !== id) })),
}))
