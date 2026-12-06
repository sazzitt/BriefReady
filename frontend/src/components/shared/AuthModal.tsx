import { useState, type FormEvent } from 'react'
import { Loader2, LogIn, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'

interface AuthModalProps {
  isOpen: boolean
  onClose: () => void
}

export function AuthModal({ isOpen, onClose }: AuthModalProps) {
  const { isConfigured, signIn, signUp, error, clearError } = useAuth()
  const [mode, setMode] = useState<'signin' | 'signup'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)

  if (!isOpen) {
    return null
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/30 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-dialog-title"
    >
      <div className="w-full max-w-md rounded-xl border border-border bg-card p-6 text-card-foreground shadow-lg">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="auth-dialog-title" className="text-lg font-semibold text-foreground">
              {mode === 'signin' ? 'Sign in to BriefReady' : 'Create your account'}
            </h2>
            <p className="mt-1 text-xs text-muted-foreground">
              Sync projects across sessions and claim anonymous drafts.
            </p>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={onClose}
            aria-label="Close sign in dialog"
          >
            <X className="size-4" aria-hidden="true" />
          </Button>
        </div>

        {!isConfigured ? (
          <div className="mt-4 rounded-lg border border-border bg-muted/60 p-3 text-xs leading-relaxed text-muted-foreground">
            Supabase authentication is not configured for this frontend build. Set{' '}
            <code className="font-mono text-foreground">VITE_SUPABASE_URL</code> and{' '}
            <code className="font-mono text-foreground">VITE_SUPABASE_ANON_KEY</code>{' '}
            to enable user sign-in. You can continue working using anonymous project tokens.
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-4 space-y-3.5">
            {mode === 'signup' ? (
              <div className="space-y-1.5">
                <label htmlFor="auth-full-name" className="block text-xs font-medium text-foreground">
                  Full name (optional)
                </label>
                <input
                  id="auth-full-name"
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  maxLength={200}
                  placeholder="Alex Rivera"
                  className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
                />
              </div>
            ) : null}

            <div className="space-y-1.5">
              <label htmlFor="auth-email" className="block text-xs font-medium text-foreground">
                Email address
              </label>
              <input
                id="auth-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@agency.com"
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="auth-password" className="block text-xs font-medium text-foreground">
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
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
              />
            </div>

            {error ? (
              <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                {error}
              </p>
            ) : null}

            {infoMessage ? (
              <p role="status" className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-900 dark:text-emerald-200">
                {infoMessage}
              </p>
            ) : null}

            <Button type="submit" disabled={submitting} className="w-full">
              {submitting ? (
                <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              ) : (
                <LogIn className="size-4" aria-hidden="true" />
              )}
              <span>{mode === 'signin' ? 'Sign In' : 'Create Account'}</span>
            </Button>

            <div className="pt-1 text-center text-xs text-muted-foreground">
              {mode === 'signin' ? (
                <button
                  type="button"
                  onClick={() => handleModeSwitch('signup')}
                  className="font-medium text-foreground underline underline-offset-4"
                >
                  Need an account? Sign up
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => handleModeSwitch('signin')}
                  className="font-medium text-foreground underline underline-offset-4"
                >
                  Already have an account? Sign in
                </button>
              )}
            </div>
          </form>
        )}
      </div>
    </div>
  )
}
