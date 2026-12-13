import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { isPublicReviewPathname } from '@/lib/client-review-helpers'

const PublicClientReviewPage = lazy(() =>
  import('@/features/client-review/PublicClientReviewPage').then((mod) => ({
    default: mod.PublicClientReviewPage,
  })),
)

const AuthenticatedWorkspaceRoot = lazy(async () => {
  const [{ default: App }, { AuthProvider }] = await Promise.all([
    import('./App.tsx'),
    import('@/components/shared/AuthProvider'),
  ])
  return {
    default: function WorkspaceShell() {
      return (
        <AuthProvider>
          <App />
        </AuthProvider>
      )
    },
  }
})

const isReviewRoute =
  typeof window !== 'undefined' && isPublicReviewPathname(window.location.pathname)

function BootFallback() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 text-[14px] text-ink-muted">
      Loading BriefReady...
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense fallback={<BootFallback />}>
      {isReviewRoute ? <PublicClientReviewPage /> : <AuthenticatedWorkspaceRoot />}
    </Suspense>
  </StrictMode>,
)
