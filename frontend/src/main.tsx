import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { AuthProvider } from '@/components/shared/AuthProvider'
import { PublicClientReviewPage } from '@/features/client-review/PublicClientReviewPage'
import { isPublicReviewPathname } from '@/lib/client-review-helpers'

const isReviewRoute =
  typeof window !== 'undefined' && isPublicReviewPathname(window.location.pathname)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isReviewRoute ? (
      <PublicClientReviewPage />
    ) : (
      <AuthProvider>
        <App />
      </AuthProvider>
    )}
  </StrictMode>,
)
