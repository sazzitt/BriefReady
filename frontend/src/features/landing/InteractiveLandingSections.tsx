import { useEffect, useRef, useState, type CSSProperties } from 'react'
import {
  Check,
  Copy,
  GitCompareArrows,
  Lock,
  MessageSquareText,
  Sparkles,
} from 'lucide-react'
import { cn } from '@/lib/utils'

interface SampleCitation {
  id: string
  pdfLine: string
  highlightClass: string
  badge: string
  badgeClass: string
  title: string
  quote: string
  meta: string
  toneLabel: string
}

const SAMPLE_CITATIONS: SampleCitation[] = [
  {
    id: 'cart',
    pdfLine: '1. Users can add products to a shopping cart and update quantities.',
    highlightClass: 'bg-champagne-soft text-ink ring-champagne/60',
    badge: 'CONFIRMED',
    badgeClass: 'bg-olive-bg text-olive-fg',
    title: 'Shopping Cart Management',
    quote: '“add products to a shopping cart and update quantities”',
    meta: 'p. 1 · Explicit · Document',
    toneLabel: 'Grounded',
  },
  {
    id: 'gateway',
    pdfLine: '3. Payment gateway is not selected yet.',
    highlightClass: 'bg-terracotta-bg/85 text-terracotta-fg ring-terracotta/45',
    badge: 'UNCLEAR',
    badgeClass: 'bg-terracotta-bg text-terracotta-fg',
    title: 'Checkout Payment Provider',
    quote: '“Payment gateway is not selected yet.”',
    meta: 'p. 1 · Conflict / Clarification Queued',
    toneLabel: 'Needs Input',
  },
  {
    id: 'hosting',
    pdfLine: 'Not mentioned: Production hosting & uptime SLA target.',
    highlightClass: 'bg-crimson-bg/75 text-crimson-fg ring-crimson/35',
    badge: 'MISSING',
    badgeClass: 'bg-crimson-bg text-crimson-fg',
    title: 'Hosting & Deployment Target',
    quote: 'Kept out of confirmed scope — source_text stays null.',
    meta: 'AI-Inferred · Clarifiable Gap',
    toneLabel: 'AI-Recommended',
  },
]

export function InteractiveAnalyzeShowcase() {
  const [selectedId, setSelectedId] = useState<string>(SAMPLE_CITATIONS[0].id)
  const active = SAMPLE_CITATIONS.find((item) => item.id === selectedId) ?? SAMPLE_CITATIONS[0]

  return (
    <div className="relative flex min-h-[380px] items-center justify-center lg:col-span-7">
      {/* Bespoke sage/vellum editorial photograph behind interactive sheets */}
      <div className="absolute inset-0 overflow-hidden rounded-[24px] border border-[#C6CEBC] shadow-[0_14px_38px_rgba(23,23,23,0.08)]">
        <img
          src="/landing/analyze-papers.jpg"
          alt="Layered ivory vellum architectural pages with champagne tabs on sage paper"
          loading="lazy"
          className="h-full w-full object-cover opacity-90"
        />
        <div
          className="absolute inset-0 bg-gradient-to-tr from-[#E6EBE0]/75 via-[#E6EBE0]/25 to-transparent"
          aria-hidden="true"
        />
      </div>

      {/* Interactive Back Sheet: Clickable PDF excerpt */}
      <div className="relative z-10 w-[86%] max-w-[430px] -translate-x-3 -translate-y-8 rounded-[18px] border border-outline bg-ivory/95 p-5 shadow-[0_16px_38px_rgba(23,23,23,0.14)] backdrop-blur-sm transition-transform duration-300 hover:-translate-y-9 sm:-translate-x-6">
        <div className="flex items-center justify-between border-b border-outline-soft pb-2.5">
          <span className="font-mono text-[10.5px] font-medium text-ink-muted">
            ShopEase_Project_Requirements.pdf
          </span>
          <span className="rounded-full bg-cream-low px-2 py-0.5 font-mono text-[9.5px] text-ink-muted">
            Click a line
          </span>
        </div>
        <div className="mt-3 space-y-2 text-[12px] leading-relaxed">
          {SAMPLE_CITATIONS.map((item) => {
            const isSelected = item.id === active.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setSelectedId(item.id)}
                className={cn(
                  'w-full rounded-[8px] px-2.5 py-2 text-left transition-all duration-200',
                  isSelected
                    ? cn(item.highlightClass, 'font-medium ring-2 shadow-sm')
                    : 'bg-ivory-high/70 text-ink-muted hover:bg-cream-low hover:text-ink',
                )}
              >
                {item.pdfLine}
              </button>
            )
          })}
          <p className="pt-1 font-mono text-[10px] text-ink-muted/75">
            Wrapped in &lt;UNTRUSTED_CLIENT_DOCUMENT&gt; boundary
          </p>
        </div>
      </div>

      {/* Front Sheet: Live Verified Extraction reacting to clicked line */}
      <div
        key={active.id}
        className="br-fade-in absolute bottom-3 right-3 z-20 w-[82%] max-w-[365px] rounded-[18px] border border-champagne/80 bg-[#FFFDF8]/96 p-5 shadow-[0_20px_48px_rgba(23,23,23,0.18)] backdrop-blur-md sm:bottom-4 sm:right-5"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.06em] text-ink-muted">
            Verified Extraction
          </span>
          <span className={cn('rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold', active.badgeClass)}>
            {active.toneLabel}
          </span>
        </div>
        <p className="font-editorial mt-2 text-[20px] font-medium leading-snug text-ink">
          {active.title}
        </p>
        <p className="font-editorial mt-1.5 text-[13.5px] italic text-ink-muted">{active.quote}</p>
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-outline-soft pt-3">
          <span className={cn('rounded-full px-2.5 py-0.5 text-[10px] font-semibold', active.badgeClass)}>
            {active.badge}
          </span>
          <span className="font-mono text-[10px] text-ink-muted">{active.meta}</span>
        </div>
      </div>
    </div>
  )
}

const DELIVERABLE_ITEMS = [
  { id: 'forms', label: 'Inspection form builder' },
  { id: 'sync', label: 'Offline photo sync engine' },
  { id: 'qa', label: 'iOS & Android release QA' },
]

const VERSIONS = ['v4', 'v3', 'v2', 'v1'] as const

const VERSION_NOTES: Record<
  string,
  { label: string; summary: string; diffKind: 'add' | 'mod'; diffLine: string; hash: string }
> = {
  v4: {
    label: 'USER_EDITED · Current',
    summary: 'Team finalized mobile launch target & photo retention.',
    diffKind: 'add',
    diffLine: '+ 90-day field photo retention',
    hash: 'sha256:7d4a…91e2',
  },
  v3: {
    label: 'CLARIFICATION',
    summary: 'Client confirmed offline mode required for rural sites.',
    diffKind: 'add',
    diffLine: '+ Offline sync queue approved',
    hash: 'sha256:3c81…f40b',
  },
  v2: {
    label: 'RESTORED',
    summary: 'Non-destructive restore of v1 baseline preserved v3 history.',
    diffKind: 'mod',
    diffLine: '~ Restored v1 baseline cleanly',
    hash: 'sha256:5e2b…0c7a',
  },
  v1: {
    label: 'AI_GENERATED',
    summary: 'Initial cited synthesis from prompt + FieldOps RFP p. 2.',
    diffKind: 'add',
    diffLine: '+ Cited FieldOps RFP p. 2 scope',
    hash: 'sha256:1b9d…63f5',
  },
}

const CLARIFICATION_ITEMS = [
  {
    id: 'CLR-002',
    priority: 'HIGH · CLR-002',
    priorityClass: 'text-crimson-fg',
    accentBarClass: 'bg-crimson',
    question: 'Should technicians work offline in low-signal zones?',
    note: 'Determines local sync queue & conflict handling.',
  },
  {
    id: 'CLR-005',
    priority: 'MEDIUM · CLR-005',
    priorityClass: 'text-terracotta-fg',
    accentBarClass: 'bg-terracotta',
    question: 'Which SSO provider for enterprise logins?',
    note: 'Sets SAML 2.0, Google, or magic-link auth scope.',
  },
] as const

export function InteractiveStructureGrid() {
  const gridRef = useRef<HTMLDivElement | null>(null)
  const pulseTimerRef = useRef<number | null>(null)
  const pulseRafRef = useRef<number | null>(null)

  const [isVisible, setIsVisible] = useState(false)
  const [pulsedCards, setPulsedCards] = useState<string[]>([])
  const [openClarification, setOpenClarification] = useState<string>('CLR-002')
  const [briefTab, setBriefTab] = useState<'scope' | 'assumptions'>('scope')
  const [checkedDeliverables, setCheckedDeliverables] = useState<string[]>(['forms'])
  const [selectedVersion, setSelectedVersion] = useState<string>('v4')

  useEffect(() => {
    const node = gridRef.current
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches

    if (prefersReduced || typeof IntersectionObserver === 'undefined' || !node) {
      const raf = window.requestAnimationFrame(() => setIsVisible(true))
      return () => window.cancelAnimationFrame(raf)
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setIsVisible(true)
          observer.disconnect()
        }
      },
      { threshold: 0.12, rootMargin: '0px 0px -24px 0px' },
    )

    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    return () => {
      if (pulseTimerRef.current !== null) window.clearTimeout(pulseTimerRef.current)
      if (pulseRafRef.current !== null) window.cancelAnimationFrame(pulseRafRef.current)
    }
  }, [])

  function triggerSync(targets: string[]) {
    if (pulseTimerRef.current !== null) {
      window.clearTimeout(pulseTimerRef.current)
      pulseTimerRef.current = null
    }
    if (pulseRafRef.current !== null) {
      window.cancelAnimationFrame(pulseRafRef.current)
      pulseRafRef.current = null
    }
    setPulsedCards([])
    pulseRafRef.current = window.requestAnimationFrame(() => {
      pulseRafRef.current = null
      setPulsedCards(targets)
      pulseTimerRef.current = window.setTimeout(() => {
        setPulsedCards([])
        pulseTimerRef.current = null
      }, 760)
    })
  }

  function toggleDeliverable(id: string) {
    setCheckedDeliverables((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    )
    triggerSync(['version'])
  }

  const versionDetail = VERSION_NOTES[selectedVersion] ?? VERSION_NOTES.v4
  const verIdx = Math.max(0, VERSIONS.indexOf(selectedVersion as (typeof VERSIONS)[number]))

  return (
    <div
      ref={gridRef}
      data-visible={isVisible ? 'true' : 'false'}
      className="br-struct-grid mt-10"
    >
      <div
        className="br-struct-connector pointer-events-none mb-3 hidden h-px w-full bg-gradient-to-r from-champagne/20 via-champagne/65 to-champagne/20 lg:block"
        aria-hidden="true"
      />
      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {/* Card 1: Interactive Clarifications */}
        <article
          style={{ '--br-stagger': '0ms' } as CSSProperties}
          data-sync-pulse={pulsedCards.includes('clarifications') ? 'true' : 'false'}
          className="br-struct-card flex flex-col justify-between rounded-[20px] border border-outline/80 bg-ivory p-5 shadow-[0_6px_20px_rgba(23,23,23,0.05)] transition-shadow hover:shadow-[0_12px_28px_rgba(23,23,23,0.08)]"
        >
          <div>
            <p className="font-editorial text-[20px] font-medium text-ink">Clarifications</p>
            <p className="mt-1 text-[12.5px] text-ink-muted">
              Click a question to preview its scope impact.
            </p>
          </div>
          <div className="mt-6 space-y-2">
            {CLARIFICATION_ITEMS.map((item) => {
              const isOpen = openClarification === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  data-open={isOpen ? 'true' : 'false'}
                  aria-expanded={isOpen}
                  onClick={() => {
                    setOpenClarification(isOpen ? '' : item.id)
                    triggerSync(['brief', 'version'])
                  }}
                  className={cn(
                    'relative w-full overflow-hidden rounded-[10px] border p-2.5 pl-3 text-left text-[11.5px] transition-colors',
                    isOpen
                      ? 'border-champagne/80 bg-[#FBF6EA]'
                      : 'border-outline-soft bg-ivory-high hover:border-outline',
                  )}
                >
                  <span
                    className={cn('br-clr-accent absolute inset-y-0 left-0 w-[2.5px]', item.accentBarClass)}
                    aria-hidden="true"
                  />
                  <span className={cn('font-mono text-[9.5px] font-semibold', item.priorityClass)}>
                    {item.priority}
                  </span>
                  <p className="mt-1 font-medium text-ink">{item.question}</p>
                  <div className="br-accordion-grid" data-open={isOpen ? 'true' : 'false'}>
                    <div className="br-accordion-inner">
                      <p className="mt-1.5 border-t border-champagne/35 pt-1.5 text-[11px] text-ink-muted">
                        {item.note}
                      </p>
                    </div>
                  </div>
                </button>
              )
            })}
          </div>
        </article>

        {/* Card 2: Interactive Project Brief Tabs */}
        <article
          style={{ '--br-stagger': '70ms' } as CSSProperties}
          data-sync-pulse={pulsedCards.includes('brief') ? 'true' : 'false'}
          className="br-struct-card flex flex-col justify-between rounded-[20px] border border-outline/80 bg-ivory p-5 shadow-[0_6px_20px_rgba(23,23,23,0.05)] transition-shadow hover:shadow-[0_12px_28px_rgba(23,23,23,0.08)]"
        >
          <div>
            <p className="font-editorial text-[20px] font-medium text-ink">Project Brief</p>
            <p className="mt-1 text-[12.5px] text-ink-muted">
              Editable brief separating confirmed scope vs. assumptions.
            </p>
          </div>
          <div className="mt-6">
            <div className="relative grid grid-cols-2 rounded-full border border-outline bg-ivory-high p-0.5 text-[10.5px] font-medium">
              <span
                aria-hidden="true"
                style={{ transform: briefTab === 'scope' ? 'translateX(0%)' : 'translateX(100%)' }}
                className="br-seg-thumb pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc(50%-2px)] rounded-full bg-primary shadow-sm"
              />
              <button
                type="button"
                aria-pressed={briefTab === 'scope'}
                onClick={() => {
                  if (briefTab !== 'scope') {
                    setBriefTab('scope')
                    triggerSync(['deliverables', 'version'])
                  }
                }}
                className={cn(
                  'relative z-10 rounded-full px-3 py-1 transition-colors duration-200',
                  briefTab === 'scope' ? 'text-ivory' : 'text-ink-muted hover:text-ink',
                )}
              >
                In Scope
              </button>
              <button
                type="button"
                aria-pressed={briefTab === 'assumptions'}
                onClick={() => {
                  if (briefTab !== 'assumptions') {
                    setBriefTab('assumptions')
                    triggerSync(['deliverables', 'version'])
                  }
                }}
                className={cn(
                  'relative z-10 rounded-full px-3 py-1 transition-colors duration-200',
                  briefTab === 'assumptions' ? 'text-ivory' : 'text-ink-muted hover:text-ink',
                )}
              >
                Assumptions
              </button>
            </div>
            <div
              key={briefTab}
              className="br-diff-swap mt-2.5 rounded-[12px] border border-champagne/60 bg-[#FBF6EA] p-3.5"
            >
              {briefTab === 'scope' ? (
                <>
                  <p className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.06em] text-olive-fg">
                    Confirmed Only
                  </p>
                  <p className="font-editorial mt-1.5 text-[15.5px] font-medium leading-snug text-ink">
                    FieldOps Mobile Inspection App
                  </p>
                  <p className="mt-2 border-t border-champagne/35 pt-2 text-[11px] text-ink-muted">
                    Photo logs, checklists &amp; supervisor sign-off (p. 2).
                  </p>
                </>
              ) : (
                <>
                  <p className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.06em] text-terracotta-fg">
                    AI-Recommended
                  </p>
                  <p className="mt-1.5 inline-flex items-start gap-1.5 text-[12px] leading-snug text-ink">
                    <Sparkles
                      className="br-glint mt-0.5 size-3.5 shrink-0 text-champagne"
                      aria-hidden="true"
                    />
                    <span>Push alerts, offline retries &amp; SLA awaiting sign-off.</span>
                  </p>
                </>
              )}
            </div>
          </div>
        </article>

        {/* Card 3: Interactive Deliverables Checklist */}
        <article
          style={{ '--br-stagger': '140ms' } as CSSProperties}
          data-sync-pulse={pulsedCards.includes('deliverables') ? 'true' : 'false'}
          className="br-struct-card flex flex-col justify-between rounded-[20px] border border-outline/80 bg-ivory p-5 shadow-[0_6px_20px_rgba(23,23,23,0.05)] transition-shadow hover:shadow-[0_12px_28px_rgba(23,23,23,0.08)]"
        >
          <div>
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="font-editorial text-[20px] font-medium text-ink">Deliverables</p>
                <p className="mt-1 text-[12.5px] text-ink-muted">
                  Check off milestones as work ships.
                </p>
              </div>
              <span className="shrink-0 rounded-full bg-olive-bg px-2 py-0.5 font-mono text-[10px] font-semibold text-olive-fg">
                <span key={checkedDeliverables.length} className="br-count-tick inline-block">
                  {checkedDeliverables.length}
                </span>
                /{DELIVERABLE_ITEMS.length}
              </span>
            </div>
            <div
              className="mt-3 h-[2px] w-full overflow-hidden rounded-full bg-outline-soft"
              aria-hidden="true"
            >
              <div
                className="br-progress-fill h-full w-full rounded-full bg-olive"
                style={{ transform: `scaleX(${checkedDeliverables.length / DELIVERABLE_ITEMS.length})` }}
              />
            </div>
          </div>
          <ul className="mt-6 space-y-2 text-[12px]">
            {DELIVERABLE_ITEMS.map((item) => {
              const done = checkedDeliverables.includes(item.id)
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    aria-pressed={done}
                    onClick={() => toggleDeliverable(item.id)}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-[8px] px-2.5 py-2 text-left transition-colors',
                      done
                        ? 'bg-olive-bg/80 text-olive-fg'
                        : 'bg-ivory-high text-ink hover:bg-cream-low',
                    )}
                  >
                    {done ? (
                      <svg
                        viewBox="0 0 16 16"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        className="size-3.5 shrink-0 text-olive-fg"
                        aria-hidden="true"
                      >
                        <circle cx="8" cy="8" r="6.5" strokeOpacity="0.45" />
                        <path
                          d="m5.1 8.2 1.9 1.9 3.9-4.1"
                          pathLength="100"
                          className="br-struct-check-path"
                        />
                      </svg>
                    ) : (
                      <span className="size-3.5 shrink-0 rounded-full border border-outline" />
                    )}
                    <span
                      data-done={done ? 'true' : 'false'}
                      className={cn('br-strike-text transition-opacity duration-200', done && 'opacity-75')}
                    >
                      {item.label}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </article>

        {/* Card 4: Interactive Version Diff */}
        <article
          style={{ '--br-stagger': '210ms' } as CSSProperties}
          data-sync-pulse={pulsedCards.includes('version') ? 'true' : 'false'}
          className="br-struct-card flex flex-col justify-between rounded-[20px] border border-outline/80 bg-ivory p-5 shadow-[0_6px_20px_rgba(23,23,23,0.05)] transition-shadow hover:shadow-[0_12px_28px_rgba(23,23,23,0.08)]"
        >
          <div>
            <p className="font-editorial text-[20px] font-medium text-ink">Version Diff</p>
            <p className="mt-1 text-[12.5px] text-ink-muted">
              Select a snapshot to inspect what changed.
            </p>
          </div>
          <div className="mt-5 space-y-1.5 font-mono text-[10.5px]">
            <div className="relative grid grid-cols-4 rounded-[10px] border border-outline bg-ivory-high p-0.5">
              <span
                aria-hidden="true"
                style={{ transform: `translateX(${verIdx * 100}%)` }}
                className="br-seg-thumb pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc(25%-1px)] rounded-[7px] bg-primary shadow-sm"
              />
              {VERSIONS.map((ver) => (
                <button
                  key={ver}
                  type="button"
                  aria-pressed={selectedVersion === ver}
                  onClick={() => setSelectedVersion(ver)}
                  className={cn(
                    'relative z-10 rounded-[7px] py-1 text-center transition-colors duration-200',
                    selectedVersion === ver ? 'text-ivory' : 'text-ink-muted hover:text-ink',
                  )}
                >
                  {ver}
                </button>
              ))}
            </div>
            <div
              key={selectedVersion}
              className="br-diff-swap mt-2 rounded-[10px] border border-outline-soft bg-ivory-high p-3 font-sans"
            >
              <div className="flex items-center justify-between gap-2 font-mono text-[9.5px] text-olive-fg">
                <span>{versionDetail.label}</span>
                <GitCompareArrows
                  key={selectedVersion}
                  className="br-diff-icon-flip size-3 text-champagne"
                  aria-hidden="true"
                />
              </div>
              <p className="mt-1.5 text-[11.5px] leading-snug text-ink">{versionDetail.summary}</p>
              <p
                className={cn(
                  'mt-2 rounded-[6px] px-2 py-1 font-mono text-[9.5px] leading-snug',
                  versionDetail.diffKind === 'add'
                    ? 'bg-olive-bg/75 text-olive-fg'
                    : 'bg-champagne-soft text-ink',
                )}
              >
                {versionDetail.diffLine}
              </p>
              <p className="mt-1.5 font-mono text-[9.5px] text-ink-muted">{versionDetail.hash}</p>
            </div>
          </div>
        </article>
      </div>
    </div>
  )
}

export function InteractiveAlignShowcase() {
  const [copiedDemo, setCopiedDemo] = useState(false)
  const [replyPosted, setReplyPosted] = useState(false)
  const [decision, setDecision] = useState<'approved' | 'changes'>('approved')

  function handleCopyPreview() {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText('https://brief-ready-blush.vercel.app/review').catch(() => {})
    }
    setCopiedDemo(true)
    window.setTimeout(() => setCopiedDemo(false), 1800)
  }

  return (
    <div className="mt-12 space-y-6">
      {/* Warm editorial studio table banner */}
      <div className="br-reveal relative overflow-hidden rounded-[26px] border border-[#DDD0B6] bg-[#EFE6D5] shadow-[0_10px_34px_rgba(23,23,23,0.06)]">
        <div className="grid items-center md:grid-cols-12">
          <div className="relative h-56 overflow-hidden md:col-span-7 md:h-[290px]">
            <img
              src="/landing/align-table.jpg"
              alt="Minimal travertine studio table with open cream project brief booklet and ceramic espresso cups"
              loading="lazy"
              className="h-full w-full object-cover"
            />
          </div>
          <div className="p-6 text-left md:col-span-5 md:p-9">
            <p className="font-mono text-[10.5px] font-semibold uppercase tracking-[0.12em] text-terracotta-fg">
              Client Review Portal
            </p>
            <p className="font-editorial mt-2 text-[26px] font-medium leading-tight text-ink sm:text-[30px]">
              Feels like handing over a printed booklet — without the back-and-forth.
            </p>
            <p className="mt-2.5 text-[13.5px] leading-relaxed text-ink-muted">
              One expiring URL fragment lets stakeholders review scope, answer questions, leave
              threaded feedback, and sign off with zero login.
            </p>
          </div>
        </div>
      </div>

      {/* 3 Interactive Tinted Cards */}
      <div className="grid gap-6 lg:grid-cols-3">
        {/* Card A: Share Link with live Copy */}
        <article className="flex flex-col justify-between overflow-hidden rounded-[26px] border border-[#D4DACD] bg-[#E8ECE3] px-6 pt-8 text-center">
          <div>
            <h3 className="font-editorial text-[26px] font-medium text-ink">Share Links</h3>
            <p className="mx-auto mt-2 max-w-xs text-[13.5px] leading-relaxed text-ink-muted">
              Mint expiring links that keep tokens in URL fragments and out of storage.
            </p>
          </div>
          <div className="mx-auto mt-8 w-full max-w-[290px] rounded-t-[16px] border border-b-0 border-outline bg-ivory p-4 text-left shadow-[0_-6px_24px_rgba(23,23,23,0.08)]">
            <div className="flex items-center justify-between gap-2 text-[11px] font-semibold text-ink">
              <span className="inline-flex items-center gap-1.5">
                <Lock className="size-3.5 text-olive" aria-hidden="true" />
                /review#&lt;share_token&gt;
              </span>
              <button
                type="button"
                onClick={handleCopyPreview}
                className="inline-flex items-center gap-1 rounded-full border border-outline bg-ivory-high px-2 py-0.5 text-[10px] font-medium text-ink transition-colors hover:border-champagne"
              >
                {copiedDemo ? (
                  <>
                    <Check className="size-3 text-olive" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="size-3" aria-hidden="true" />
                    Copy
                  </>
                )}
              </button>
            </div>
            <p className="mt-2 font-mono text-[10px] text-ink-muted">
              Expires in 14 days · Revocable anytime
            </p>
            <div className="mt-3 rounded-[8px] bg-olive-bg px-3 py-1.5 text-[11px] font-medium text-olive-fg">
              Header-only X-Share-Token
            </div>
          </div>
        </article>

        {/* Card B: Interactive Thread */}
        <article className="flex flex-col justify-between overflow-hidden rounded-[26px] border border-[#DFD2BA] bg-[#F1E8D7] px-6 pt-8 text-center">
          <div>
            <h3 className="font-editorial text-[26px] font-medium text-ink">
              Threads &amp; Questions
            </h3>
            <p className="mx-auto mt-2 max-w-xs text-[13.5px] leading-relaxed text-ink-muted">
              Two-way client comments and client-initiated clarification requests in context.
            </p>
          </div>
          <div className="mx-auto mt-8 w-full max-w-[290px] space-y-2 rounded-t-[16px] border border-b-0 border-outline bg-ivory p-4 text-left shadow-[0_-6px_24px_rgba(23,23,23,0.08)]">
            <div className="rounded-[8px] bg-ivory-high p-2.5 text-[11.5px] text-ink-muted">
              &ldquo;Can we include order tracking?&rdquo;
            </div>
            {replyPosted ? (
              <div className="br-fade-in ml-4 rounded-[8px] bg-champagne-soft p-2.5 text-[11.5px] text-ink">
                Added as Phase 2 assumption — logged cleanly.
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setReplyPosted(true)}
                className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-champagne/70 bg-champagne-soft/60 px-3 py-1 text-[11px] font-medium text-ink transition-colors hover:bg-champagne-soft"
              >
                <MessageSquareText className="size-3" aria-hidden="true" />
                Send owner reply
              </button>
            )}
          </div>
        </article>

        {/* Card C: Interactive Sign-Off Decision Toggle */}
        <article className="flex flex-col justify-between overflow-hidden rounded-[26px] border border-[#DEC9BF] bg-[#F3E6DF] px-6 pt-8 text-center">
          <div>
            <h3 className="font-editorial text-[26px] font-medium text-ink">Recorded Sign-Off</h3>
            <p className="mx-auto mt-2 max-w-xs text-[13.5px] leading-relaxed text-ink-muted">
              Capture Approved or Changes Requested decisions isolated per share link.
            </p>
          </div>
          <div className="mx-auto mt-8 w-full max-w-[290px] rounded-t-[16px] border border-b-0 border-outline bg-ivory p-4 text-left shadow-[0_-6px_24px_rgba(23,23,23,0.08)]">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] font-semibold text-ink">Brief v4 Decision</span>
              <span
                className={cn(
                  'rounded-full px-2 py-0.5 text-[10px] font-semibold',
                  decision === 'approved'
                    ? 'bg-olive-bg text-olive-fg'
                    : 'bg-terracotta-bg text-terracotta-fg',
                )}
              >
                {decision === 'approved' ? 'APPROVED' : 'CHANGES'}
              </span>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => setDecision('approved')}
                className={cn(
                  'rounded-full border px-2.5 py-1 text-[10.5px] font-medium transition-colors',
                  decision === 'approved'
                    ? 'border-olive bg-olive-bg text-olive-fg'
                    : 'border-outline bg-ivory-high text-ink-muted',
                )}
              >
                Approve
              </button>
              <button
                type="button"
                onClick={() => setDecision('changes')}
                className={cn(
                  'rounded-full border px-2.5 py-1 text-[10.5px] font-medium transition-colors',
                  decision === 'changes'
                    ? 'border-terracotta bg-terracotta-bg text-terracotta-fg'
                    : 'border-outline bg-ivory-high text-ink-muted',
                )}
              >
                Request changes
              </button>
            </div>
          </div>
        </article>
      </div>
    </div>
  )
}
