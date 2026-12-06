import { useState, type FormEvent } from 'react'
import { Check, Copy, Edit3, Loader2, RefreshCw, Save, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { formatBriefAsMarkdown, splitLinesToList } from '@/lib/workspace-helpers'
import type { PersistedBrief, ProjectBrief } from '@/types'

interface ProjectBriefViewProps {
  persistedBrief: PersistedBrief
  isSaving: boolean
  isRegenerating: boolean
  onSaveEdits: (brief: ProjectBrief) => Promise<void>
  onRegenerate: () => Promise<void>
}

interface BriefSectionSpec {
  key: keyof Pick<
    ProjectBrief,
    'objectives' | 'scope_in' | 'scope_out' | 'target_users' | 'constraints' | 'assumptions'
  >
  label: string
  emptyLabel: string
}

const BRIEF_SECTIONS: BriefSectionSpec[] = [
  { key: 'objectives', label: 'Objectives', emptyLabel: 'No objectives listed.' },
  { key: 'scope_in', label: 'In Scope', emptyLabel: 'No confirmed in-scope items yet.' },
  { key: 'scope_out', label: 'Out of Scope', emptyLabel: 'No explicit exclusions listed.' },
  { key: 'target_users', label: 'Target Users', emptyLabel: 'No user personas specified.' },
  { key: 'constraints', label: 'Constraints', emptyLabel: 'No constraints specified.' },
  { key: 'assumptions', label: 'Working Assumptions', emptyLabel: 'No open assumptions.' },
]

export function ProjectBriefView({
  persistedBrief,
  isSaving,
  isRegenerating,
  onSaveEdits,
  onRegenerate,
}: ProjectBriefViewProps) {
  const [isEditing, setIsEditing] = useState(false)
  const [copied, setCopied] = useState(false)
  const [title, setTitle] = useState(persistedBrief.brief.title)
  const [summary, setSummary] = useState(persistedBrief.brief.summary)
  const [listText, setListText] = useState<Record<BriefSectionSpec['key'], string>>({
    objectives: persistedBrief.brief.objectives.join('\n'),
    scope_in: persistedBrief.brief.scope_in.join('\n'),
    scope_out: persistedBrief.brief.scope_out.join('\n'),
    target_users: persistedBrief.brief.target_users.join('\n'),
    constraints: persistedBrief.brief.constraints.join('\n'),
    assumptions: persistedBrief.brief.assumptions.join('\n'),
  })
  const [validationError, setValidationError] = useState<string | null>(null)

  function handleOpenEditor() {
    const b = persistedBrief.brief
    setTitle(b.title)
    setSummary(b.summary)
    setListText({
      objectives: b.objectives.join('\n'),
      scope_in: b.scope_in.join('\n'),
      scope_out: b.scope_out.join('\n'),
      target_users: b.target_users.join('\n'),
      constraints: b.constraints.join('\n'),
      assumptions: b.assumptions.join('\n'),
    })
    setValidationError(null)
    setIsEditing(true)
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const trimmedTitle = title.trim()
    const trimmedSummary = summary.trim()
    if (!trimmedTitle || !trimmedSummary) {
      setValidationError('Title and executive summary cannot be empty.')
      return
    }
    setValidationError(null)
    await onSaveEdits({
      title: trimmedTitle,
      summary: trimmedSummary,
      objectives: splitLinesToList(listText.objectives),
      scope_in: splitLinesToList(listText.scope_in),
      scope_out: splitLinesToList(listText.scope_out),
      target_users: splitLinesToList(listText.target_users),
      constraints: splitLinesToList(listText.constraints),
      assumptions: splitLinesToList(listText.assumptions),
    })
    setIsEditing(false)
  }

  async function handleCopyMarkdown() {
    try {
      await navigator.clipboard.writeText(formatBriefAsMarkdown(persistedBrief.brief))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard may be unavailable in restricted contexts.
    }
  }

  return (
    <section className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs sm:p-8">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border pb-5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-border bg-muted px-2.5 py-0.5 text-xs font-medium text-foreground">
              v{persistedBrief.version}
            </span>
            <span className="text-xs text-muted-foreground">
              {persistedBrief.source_type === 'USER_EDITED'
                ? 'User Edited'
                : 'AI Generated'}
            </span>
          </div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
            {persistedBrief.brief.title}
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void handleCopyMarkdown()
            }}
          >
            {copied ? (
              <Check className="size-3.5 text-emerald-600" aria-hidden="true" />
            ) : (
              <Copy className="size-3.5" aria-hidden="true" />
            )}
            <span>{copied ? 'Copied' : 'Copy Markdown'}</span>
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isRegenerating || isSaving}
            onClick={() => {
              void onRegenerate()
            }}
          >
            {isRegenerating ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="size-3.5" aria-hidden="true" />
            )}
            <span>Regenerate from Answers</span>
          </Button>

          {!isEditing ? (
            <Button
              type="button"
              size="sm"
              disabled={isRegenerating}
              onClick={handleOpenEditor}
            >
              <Edit3 className="size-3.5" aria-hidden="true" />
              <span>Edit Brief</span>
            </Button>
          ) : null}
        </div>
      </div>

      {isEditing ? (
        <form onSubmit={handleSave} className="mt-6 space-y-5">
          <div className="space-y-1.5">
            <label htmlFor="brief-title-input" className="text-sm font-medium text-foreground">
              Brief Title
            </label>
            <input
              id="brief-title-input"
              type="text"
              maxLength={200}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="brief-summary-input" className="text-sm font-medium text-foreground">
              Executive Summary
            </label>
            <textarea
              id="brief-summary-input"
              rows={3}
              maxLength={2000}
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
            />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {BRIEF_SECTIONS.map((section) => (
              <div key={section.key} className="space-y-1.5">
                <label
                  htmlFor={`brief-${section.key}`}
                  className="text-sm font-medium text-foreground"
                >
                  {section.label} (one item per line)
                </label>
                <textarea
                  id={`brief-${section.key}`}
                  rows={4}
                  value={listText[section.key]}
                  onChange={(e) =>
                    setListText((prev) => ({
                      ...prev,
                      [section.key]: e.target.value,
                    }))
                  }
                  className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
                />
              </div>
            ))}
          </div>

          {validationError ? (
            <p role="alert" className="text-sm font-medium text-destructive">
              {validationError}
            </p>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Button type="submit" disabled={isSaving}>
              {isSaving ? (
                <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              ) : (
                <Save className="size-4" aria-hidden="true" />
              )}
              <span>Save New Version</span>
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={isSaving}
              onClick={() => setIsEditing(false)}
            >
              <X className="size-4" aria-hidden="true" />
              <span>Cancel</span>
            </Button>
          </div>
        </form>
      ) : (
        <div className="mt-6 space-y-6">
          <div>
            <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              Executive Summary
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-foreground">
              {persistedBrief.brief.summary}
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {BRIEF_SECTIONS.map((section) => {
              const items = persistedBrief.brief[section.key]
              return (
                <div
                  key={section.key}
                  className="rounded-lg border border-border bg-background p-4"
                >
                  <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    {section.label}
                  </h2>
                  {items.length > 0 ? (
                    <ul className="mt-2.5 list-disc space-y-1.5 pl-4 text-sm text-foreground">
                      {items.map((item, index) => (
                        <li key={`${section.key}-${index}`}>{item}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-2 text-xs text-muted-foreground">
                      {section.emptyLabel}
                    </p>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}
