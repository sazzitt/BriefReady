import { useState, type FormEvent } from 'react'
import { Loader2, LogIn, Sparkles, X } from 'lucide-react'
import { BrandMark } from '@/components/shared/BrandMark'
import { useAuth } from '@/hooks/useAuth'

interface AuthModalProps {
  isOpen: boolean
  onClose: () => void
}

export function AuthModal({ isOpen, onClose }: AuthModalProps) {
  const {
    isConfigured,
    signIn,
    signUp,
    signInAsJudge,
    isSigningInAsJudge,
    error,
    clearError,
  } = useAuth()
  const [mode, setMode] = useState<'signin' | 'signup'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submittingJudge, setSubmittingJudge] = useState(false)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)

  if (!isOpen) {
    return null
  }

  async function handleJudgeSignIn() {
    setInfoMessage(null)
    setSubmittingJudge(true)
    try {
      const result = await signInAsJudge()
      if (result.ok) {
        onClose()
      }
    } finally {
      setSubmittingJudge(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setInfoMessage(null)
    setSubmitting(true)
    try {
      if (mode === 'signin') {
        const result = await signIn({ email, password })
        if (result.ok) {
          onClose()
        }
      } else {
        const result = await signUp({ email, password, fullName })
        if (result.ok) {
          if (result.requiresEmailConfirmation) {
            setInfoMessage('Check your email to confirm your account before signing in.')
          } else {
            onClose()
          }
        }
      }
    } finally {
      setSubmitting(false)
    }
  }

  function handleModeSwitch(nextMode: 'signin' | 'signup') {
    setMode(nextMode)
    setInfoMessage(null)
    clearError()
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-primary/40 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-dialog-title"
    >
      <div className="w-full max-w-md rounded-[14px] border border-outline bg-ivory p-6 text-ink shadow-[0_8px_32px_rgba(23,23,23,0.12)]">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <BrandMark size="sm" />
            <div>
              <h2 id="auth-dialog-title" className="text-[18px] font-semibold text-ink">
                {mode === 'signin' ? 'Sign in to BriefReady' : 'Create your account'}
              </h2>
              <p className="mt-0.5 text-[12px] text-ink-muted">
                Sync projects across sessions and claim anonymous drafts.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close sign in dialog"
            className="inline-flex size-8 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-cream-low hover:text-ink"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>

        {!isConfigured ? (
          <div className="mt-4 rounded-[8px] border border-outline bg-ivory-high p-3.5 text-[12px] leading-relaxed text-ink-muted">
            Supabase authentication is not configured for this frontend build. Set{' '}
            <code className="font-mono text-ink">VITE_SUPABASE_URL</code> and{' '}
            <code className="font-mono text-ink">VITE_SUPABASE_ANON_KEY</code>{' '}
            to enable user sign-in. You can continue working using anonymous project tokens.
          </div>
        ) : (
          <div className="mt-5 space-y-4">
            {mode === 'signin' ? (
              <div className="space-y-3 rounded-[10px] border border-champagne bg-ivory-high p-3.5">
                <div className="space-y-0.5">
                  <p className="text-[12px] font-semibold text-ink">
                    Hackathon Judge Evaluation
                  </p>
                  <p className="text-[11px] leading-snug text-ink-muted">
                    Instant one-click sign-in to an isolated demo workspace with the ShopEase sample.
                  </p>
                </div>
                <button
                  type="button"
                  disabled={submittingJudge || isSigningInAsJudge || submitting}
                  onClick={() => {
                    void handleJudgeSignIn()
                  }}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-[8px] bg-primary px-4 py-2.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60"
                >
                  {submittingJudge || isSigningInAsJudge ? (
                    <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
                  ) : (
                    <Sparkles className="size-4 text-champagne" aria-hidden="true" />
                  )}
                  <span>
                    {submittingJudge || isSigningInAsJudge
                      ? 'Signing in as Judge...'
                      : 'Continue as Judge — One Click'}
                  </span>
                </button>
              </div>
            ) : null}

            <form onSubmit={handleSubmit} className="space-y-4">
            {mode === 'signup' ? (
              <div className="space-y-1.5">
                <label htmlFor="auth-full-name" className="block text-[13px] font-medium text-ink">
                  Full name (optional)
                </label>
                <input
                  id="auth-full-name"
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  maxLength={200}
                  placeholder="Alex Rivera"
                  className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[14px] text-ink outline-none placeholder:text-ink-muted/70 focus:border-primary focus:ring-1 focus:ring-primary"
                />
              </div>
            ) : null}

            <div className="space-y-1.5">
              <label htmlFor="auth-email" className="block text-[13px] font-medium text-ink">
                Email address
              </label>
              <input
                id="auth-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@agency.com"
                className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[14px] text-ink outline-none placeholder:text-ink-muted/70 focus:border-primary focus:ring-1 focus:ring-primary"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="auth-password" className="block text-[13px] font-medium text-ink">
                Password
              </label>
              <input
                id="auth-password"
                type="password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Minimum 6 characters"
                className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[14px] text-ink outline-none placeholder:text-ink-muted/70 focus:border-primary focus:ring-1 focus:ring-primary"
              />
            </div>

            {error ? (
              <p
                role="alert"
                className="rounded-[8px] border border-crimson/30 bg-crimson-bg px-3 py-2 text-[12px] text-crimson-fg"
              >
                {error}
              </p>
            ) : null}

            {infoMessage ? (
              <p
                role="status"
                className="rounded-[8px] border border-olive/30 bg-olive-bg px-3 py-2 text-[12px] text-olive-fg"
              >
                {infoMessage}
              </p>
            ) : null}

            <button
              type="submit"
              disabled={submitting}
              className="inline-flex w-full items-center justify-center gap-2 rounded-[8px] bg-primary px-4 py-2.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60"
            >
              {submitting ? (
                <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
              ) : (
                <LogIn className="size-4 text-champagne" aria-hidden="true" />
              )}
              <span>{mode === 'signin' ? 'Sign In' : 'Create Account'}</span>
            </button>

            <div className="pt-1 text-center text-[12px] text-ink-muted">
              {mode === 'signin' ? (
                <button
                  type="button"
                  onClick={() => handleModeSwitch('signup')}
                  className="font-medium text-ink underline underline-offset-4 hover:text-primary"
                >
                  Need an account? Sign up
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => handleModeSwitch('signin')}
                  className="font-medium text-ink underline underline-offset-4 hover:text-primary"
                >
                  Already have an account? Sign in
                </button>
              )}
            </div>
          </form>
          </div>
        )}
      </div>
    </div>
  )
}
