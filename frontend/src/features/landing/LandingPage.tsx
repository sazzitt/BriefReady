import { useEffect, useRef, useState, type CSSProperties, type MouseEvent } from 'react'
import {
  AlertCircle,
  ArrowUpRight,
  BookOpen,
  Check,
  CheckCircle2,
  Clock,
  FileCheck2,
  FileSearch,
  FileText,
  GitCompareArrows,
  HelpCircle,
  History,
  Layers,
  Loader2,
  Lock,
  Menu,
  MessageSquareText,
  ScanText,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from 'lucide-react'
import { AuthModal } from '@/components/shared/AuthModal'
import { BrandMark } from '@/components/shared/BrandMark'
import { AnimatedAnchorPillars } from '@/features/landing/AnimatedAnchorPillars'
import { HeroPreviewFrame } from '@/features/landing/HeroPreviewFrame'
import { useAuth } from '@/hooks/useAuth'
import {
  InteractiveAlignShowcase,
  InteractiveAnalyzeShowcase,
  InteractiveStructureGrid,
} from '@/features/landing/InteractiveLandingSections'
import { cn } from '@/lib/utils'

interface LandingPageProps {
  onEnterWorkspace: (event?: MouseEvent<HTMLButtonElement>) => void
}

type HeroViewId = 'workspace' | 'results' | 'brief' | 'review'
type NavMenuId = 'analyze' | 'structure' | 'align' | 'security'

interface MegaMenuCard {
  icon: typeof FileText
  title: string
  description: string
  href: string
}

interface MegaMenuQuickLink {
  icon: typeof FileText
  label: string
  action: 'anchor' | 'workspace' | 'judge' | 'external'
  href?: string
}

interface NavMenuConfig {
  id: NavMenuId
  label: string
  href: string
  cards: MegaMenuCard[]
  quickLinks: MegaMenuQuickLink[]
}

const NAV_MENUS: NavMenuConfig[] = [
  {
    id: 'analyze',
    label: 'Analyze',
    href: '#analyze',
    cards: [
      {
        icon: Upload,
        title: 'PDF & DOCX Intake',
        description: 'Up to 10 MB and 200 searchable pages per file.',
        href: '#analyze',
      },
      {
        icon: FileSearch,
        title: 'Verbatim Grounding',
        description: '4–12 word quotes pinned to exact PDF page numbers.',
        href: '#analyze',
      },
      {
        icon: Layers,
        title: 'Conflict Alerts',
        description: 'Surfaces clashes between typed input and attachments.',
        href: '#analyze',
      },
      {
        icon: ScanText,
        title: 'Honest OCR Flag',
        description: 'Marks scanned image-only PDFs as OCR_REQUIRED.',
        href: '#analyze',
      },
    ],
    quickLinks: [
      { icon: Upload, label: 'Try with a Document', action: 'workspace' },
      { icon: FileText, label: 'Sample ShopEase Spec', action: 'anchor', href: '#analyze' },
      { icon: Sparkles, label: 'Launch Judge Demo', action: 'judge' },
      { icon: BookOpen, label: 'GitHub Repository', action: 'external', href: 'https://github.com/sazzitt/BriefReady' },
    ],
  },
  {
    id: 'structure',
    label: 'Structure',
    href: '#structure',
    cards: [
      {
        icon: HelpCircle,
        title: 'Clarifications',
        description: 'Prioritized questions tied directly to unclear items.',
        href: '#structure',
      },
      {
        icon: FileCheck2,
        title: 'Project Brief',
        description: 'Editable brief with strict confirmed scope boundaries.',
        href: '#structure',
      },
      {
        icon: CheckCircle2,
        title: 'Deliverables',
        description: 'Actionable checklist mapped to confirmed requirements.',
        href: '#structure',
      },
      {
        icon: GitCompareArrows,
        title: 'Version Diff',
        description: 'SHA-256 snapshots with non-destructive restore.',
        href: '#structure',
      },
    ],
    quickLinks: [
      { icon: Layers, label: 'Explore All Artifacts', action: 'anchor', href: '#structure' },
      { icon: History, label: 'Version Control Flow', action: 'anchor', href: '#structure' },
      { icon: FileCheck2, label: 'Open Workspace', action: 'workspace' },
      { icon: Sparkles, label: 'Launch Judge Demo', action: 'judge' },
    ],
  },
  {
    id: 'align',
    label: 'Align',
    href: '#align',
    cards: [
      {
        icon: Lock,
        title: 'Expiring Share Links',
        description: 'Memory-only /review#token links with zero login.',
        href: '#align',
      },
      {
        icon: MessageSquareText,
        title: 'Comment Threads',
        description: 'Two-way client and owner replies in full context.',
        href: '#align',
      },
      {
        icon: HelpCircle,
        title: 'Clarification Requests',
        description: 'Clients can raise new scoping questions directly.',
        href: '#align',
      },
      {
        icon: CheckCircle2,
        title: 'Recorded Sign-Off',
        description: 'Approved or Changes Requested trail per link.',
        href: '#align',
      },
    ],
    quickLinks: [
      { icon: MessageSquareText, label: 'Client Review Portal', action: 'anchor', href: '#align' },
      { icon: History, label: 'Brief Version History', action: 'anchor', href: '#structure' },
      { icon: FileCheck2, label: 'Open Workspace', action: 'workspace' },
      { icon: BookOpen, label: 'GitHub Repository', action: 'external', href: 'https://github.com/sazzitt/BriefReady' },
    ],
  },
  {
    id: 'security',
    label: 'Security',
    href: '#security',
    cards: [
      {
        icon: ShieldCheck,
        title: 'PostgreSQL RLS',
        description: 'Strategy B NOBYPASSRLS role with local GUCs.',
        href: '#security',
      },
      {
        icon: Lock,
        title: 'SHA-256 Tokens',
        description: 'Claim and review tokens hashed strictly server-side.',
        href: '#security',
      },
      {
        icon: FileText,
        title: 'Private Storage',
        description: 'Non-public briefready-documents bucket access.',
        href: '#security',
      },
      {
        icon: AlertCircle,
        title: 'Prompt Isolation',
        description: 'Untrusted document tags prevent directive injection.',
        href: '#security',
      },
    ],
    quickLinks: [
      { icon: ShieldCheck, label: 'Security Architecture', action: 'anchor', href: '#security' },
      { icon: FileCheck2, label: 'Open Workspace', action: 'workspace' },
      { icon: Sparkles, label: 'Launch Judge Demo', action: 'judge' },
      { icon: BookOpen, label: 'GitHub Repository', action: 'external', href: 'https://github.com/sazzitt/BriefReady' },
    ],
  },
]

const NAV_LINKS = NAV_MENUS.map(({ label, href }) => ({ label, href }))

interface HeroChapter {
  id: NavMenuId
  index: string
  label: string
  startSec: number
  endSec: number
  tone: 'light' | 'dark'
  accentWord: string
  subtitle: string
  scrimClass: string
}

const HERO_CHAPTERS: HeroChapter[] = [
  {
    id: 'analyze',
    index: '01',
    label: 'Analyze',
    startSec: 0,
    endSec: 4,
    tone: 'light',
    accentWord: 'clear',
    subtitle:
      'Drop client emails, PDFs, and DOCX attachments together — BriefReady reads every page verbatim.',
    scrimClass: 'bg-gradient-to-b from-[#F5EFE2]/76 via-[#F5EFE2]/44 to-[#F3EFE5]/88',
  },
  {
    id: 'structure',
    index: '02',
    label: 'Structure',
    startSec: 4,
    endSec: 8,
    tone: 'light',
    accentWord: 'cited',
    subtitle:
      'Confirmed requirements stay pinned to exact PDF pages, while AI gaps are labeled cleanly apart.',
    scrimClass: 'bg-gradient-to-b from-[#E6EBE0]/78 via-[#E6EBE0]/46 to-[#F3EFE5]/90',
  },
  {
    id: 'align',
    index: '03',
    label: 'Align',
    startSec: 8,
    endSec: 12,
    tone: 'light',
    accentWord: 'calm',
    subtitle:
      'Share expiring /review links where clients ask questions, reply in threads, and approve without logging in.',
    scrimClass: 'bg-gradient-to-b from-[#F1E8D7]/78 via-[#EFE6D5]/44 to-[#F3EFE5]/90',
  },
  {
    id: 'security',
    index: '04',
    label: 'Security',
    startSec: 12,
    endSec: 16,
    tone: 'dark',
    accentWord: 'private',
    subtitle:
      'PostgreSQL RLS, SHA-256 token hashing, private storage, and untrusted document boundaries from day one.',
    scrimClass: 'bg-gradient-to-b from-[#171717]/74 via-[#171717]/48 to-[#171717]/88',
  },
]

const WORKSPACE_SHEETS = [
  {
    title: 'ShopEase Storefront',
    subtitle: 'PDF · p. 1 cited',
    status: 'In Clarification',
    tone: 'border-champagne/70 bg-[#FBF6EA]',
    dot: 'bg-terracotta',
  },
  {
    title: 'Client Portal MVP',
    subtitle: 'Brief v3 · Approved',
    status: 'Brief Ready',
    tone: 'border-olive/40 bg-[#F0F4EB]',
    dot: 'bg-olive',
  },
  {
    title: 'Payments Integration',
    subtitle: '6 open questions',
    status: 'Draft',
    tone: 'border-outline bg-ivory',
    dot: 'bg-champagne',
  },
  {
    title: 'Mobile Field App',
    subtitle: 'DOCX · 12 requirements',
    status: 'Reviewing',
    tone: 'border-terracotta/35 bg-[#F8EFEA]',
    dot: 'bg-terracotta',
  },
] as const

const SECURITY_ITEMS = [
  {
    index: '01',
    title: 'Strategy B PostgreSQL RLS',
    body: 'Every database transaction runs under the NOBYPASSRLS briefready_app role with transaction-local actor, claim-token, and share-token GUCs.',
  },
  {
    index: '02',
    title: 'SHA-256 Token Isolation',
    body: 'X-Claim-Token and public X-Share-Token headers are hashed server-side; client review links stay isolated in memory with zero account overlap.',
  },
  {
    index: '03',
    title: 'Private Document Storage',
    body: 'PDF and DOCX binaries live in the private briefready-documents bucket or non-public local directory—never exposed via public URLs.',
  },
  {
    index: '04',
    title: 'Prompt-Injection Boundaries',
    body: 'Extracted text is wrapped inside <UNTRUSTED_CLIENT_DOCUMENT> blocks so embedded instructions cannot alter classification or grounding rules.',
  },
] as const

function HeroAppWindow() {
  const [activeView, setActiveView] = useState<HeroViewId>('workspace')

  const sidebarItems: Array<{ id: HeroViewId; label: string; icon: typeof FileText }> = [
    { id: 'workspace', label: 'All Projects', icon: FileText },
    { id: 'results', label: 'Requirements', icon: FileSearch },
    { id: 'brief', label: 'Brief v4', icon: FileCheck2 },
    { id: 'review', label: 'Client Review', icon: MessageSquareText },
  ]

  return (
    <div className="mx-auto w-full max-w-[960px] overflow-hidden rounded-t-[20px] border border-b-0 border-outline bg-ivory text-left shadow-[0_-8px_40px_rgba(23,23,23,0.08),0_20px_50px_rgba(23,23,23,0.14)]">
      {/* Window bar */}
      <div className="flex items-center justify-between border-b border-outline-soft bg-ivory-high px-4 py-2.5">
        <div className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-full bg-outline" aria-hidden="true" />
          <span className="size-2.5 rounded-full bg-outline" aria-hidden="true" />
          <span className="size-2.5 rounded-full bg-champagne" aria-hidden="true" />
        </div>
        <span className="font-mono text-[11px] text-ink-muted">
          BriefReady — Sample ShopEase Workspace
        </span>
        <span className="rounded-full border border-champagne/50 bg-champagne-soft px-2.5 py-0.5 text-[10px] font-medium text-ink">
          Preview
        </span>
      </div>

      {/* App body */}
      <div className="grid min-h-[290px] sm:grid-cols-[200px_1fr]">
        {/* Dark miniature sidebar matching actual BriefReady shell */}
        <aside className="hidden flex-col justify-between bg-sidebar p-3.5 text-sidebar-foreground sm:flex">
          <div>
            <div className="flex items-center gap-2 px-2 pb-4">
              <BrandMark size="sm" />
              <span className="text-[13px] font-semibold tracking-[-0.01em] text-cream">
                BriefReady
              </span>
            </div>
            <div className="space-y-1" role="tablist" aria-label="Workspace preview views">
              {sidebarItems.map((item) => {
                const Icon = item.icon
                const isActive = activeView === item.id
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    id={`hero-tab-${item.id}`}
                    aria-selected={isActive}
                    aria-controls={`hero-panel-${item.id}`}
                    onClick={() => setActiveView(item.id)}
                    className={cn(
                      'flex w-full items-center gap-2.5 rounded-[8px] px-2.5 py-2 text-left text-[12px] font-medium transition-colors',
                      isActive
                        ? 'bg-sidebar-surface text-cream'
                        : 'text-sidebar-muted hover:bg-sidebar-surface/55 hover:text-cream',
                    )}
                  >
                    <Icon
                      className={cn('size-3.5 shrink-0', isActive ? 'text-champagne' : '')}
                      aria-hidden="true"
                    />
                    <span>{item.label}</span>
                  </button>
                )
              })}
            </div>
          </div>
          <div className="rounded-[8px] border border-sidebar-surface bg-sidebar-surface/50 px-2.5 py-2 font-mono text-[10px] text-sidebar-muted">
            RLS · Brief v4 · Active
          </div>
        </aside>

        {/* Mobile tab strip */}
        <div
          className="flex gap-1 overflow-x-auto border-b border-outline-soft bg-sidebar px-3 py-2 sm:hidden"
          role="tablist"
          aria-label="Workspace preview views"
        >
          {sidebarItems.map((item) => {
            const isActive = activeView === item.id
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => setActiveView(item.id)}
                className={cn(
                  'shrink-0 rounded-full px-3 py-1 text-[11px] font-medium transition-colors',
                  isActive
                    ? 'bg-ivory text-ink'
                    : 'text-sidebar-muted hover:text-cream',
                )}
              >
                {item.label}
              </button>
            )
          })}
        </div>

        {/* Main cream/ivory preview panel */}
        <div
          id={`hero-panel-${activeView}`}
          role="tabpanel"
          aria-labelledby={`hero-tab-${activeView}`}
          className="bg-ivory p-5 pb-6 sm:p-6"
        >
          {activeView === 'workspace' ? (
            <div>
              <div className="flex flex-wrap items-end justify-between gap-2 pb-4">
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-ink-muted">
                    Client Discovery Desk
                  </p>
                  <p className="font-editorial mt-0.5 text-[22px] font-medium leading-tight text-ink">
                    Active Project Briefs
                  </p>
                </div>
                <span className="font-mono text-[11px] text-ink-muted">
                  4 sample documents
                </span>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {WORKSPACE_SHEETS.map((sheet) => (
                  <div
                    key={sheet.title}
                    className={cn(
                      'flex min-h-[155px] flex-col justify-between rounded-[14px] border p-4 transition-transform duration-200 hover:-translate-y-0.5',
                      sheet.tone,
                    )}
                  >
                    <div>
                      <span
                        className={cn('inline-block size-2 rounded-full', sheet.dot)}
                        aria-hidden="true"
                      />
                      <p className="font-editorial mt-3 text-[17px] font-medium leading-snug text-ink">
                        {sheet.title}
                      </p>
                      <p className="mt-1 font-mono text-[10px] text-ink-muted">
                        {sheet.subtitle}
                      </p>
                    </div>
                    <p className="border-t border-outline/60 pt-2 text-[11px] font-medium text-ink">
                      {sheet.status}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ) : activeView === 'results' ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-end justify-between gap-2 border-b border-outline-soft pb-3">
                <p className="font-editorial text-[21px] font-medium text-ink">
                  Source-Attributed Requirements
                </p>
                <div className="flex items-center gap-1.5 font-mono text-[10px] font-medium">
                  <span className="rounded-full bg-olive-bg px-2.5 py-0.5 text-olive-fg">
                    Confirmed
                  </span>
                  <span className="rounded-full bg-terracotta-bg px-2.5 py-0.5 text-terracotta-fg">
                    Unclear
                  </span>
                  <span className="rounded-full bg-crimson-bg px-2.5 py-0.5 text-crimson-fg">
                    Missing
                  </span>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-outline bg-ivory-high px-4 py-3">
                <div>
                  <p className="text-[13px] font-semibold text-ink">
                    REQ-004 · Product search by name
                  </p>
                  <p className="font-editorial mt-0.5 text-[14px] italic text-ink-muted">
                    &ldquo;Product search by name must be supported.&rdquo;
                  </p>
                </div>
                <span className="rounded-full border border-outline bg-ivory px-2.5 py-1 font-mono text-[10px] text-ink">
                  ShopEase_Requirements.pdf (p. 1)
                </span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-outline bg-ivory-high px-4 py-3">
                <div>
                  <p className="text-[13px] font-semibold text-ink">
                    REQ-015 · Payment gateway undecided
                  </p>
                  <p className="mt-0.5 text-[12px] text-ink-muted">
                    Routed to prioritized clarification questions for the client.
                  </p>
                </div>
                <span className="rounded-full bg-terracotta-bg px-2.5 py-0.5 font-mono text-[10px] font-semibold text-terracotta-fg">
                  UNCLEAR
                </span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-outline bg-ivory-high px-4 py-3">
                <div>
                  <p className="text-[13px] font-semibold text-ink">
                    REQ-018 · Hosting &amp; deployment target
                  </p>
                  <p className="mt-0.5 text-[12px] text-ink-muted">
                    Kept outside confirmed scope until verified.
                  </p>
                </div>
                <span className="rounded-full bg-crimson-bg px-2.5 py-0.5 font-mono text-[10px] font-semibold text-crimson-fg">
                  MISSING · AI-INFERRED
                </span>
              </div>
            </div>
          ) : activeView === 'brief' ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-end justify-between gap-2 border-b border-outline-soft pb-3">
                <p className="font-editorial text-[21px] font-medium text-ink">
                  ShopEase — Responsive E-Commerce Brief
                </p>
                <span className="rounded-full border border-champagne bg-champagne-soft px-2.5 py-0.5 font-mono text-[10px] font-semibold text-ink">
                  v4 · AI_GENERATED
                </span>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-[12px] border border-outline bg-ivory-high p-3.5">
                  <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-olive-fg">
                    Confirmed Scope
                  </p>
                  <ul className="mt-2 space-y-1.5 text-[12.5px] text-ink">
                    <li className="flex items-start gap-2">
                      <Check className="mt-0.5 size-3.5 shrink-0 text-olive" aria-hidden="true" />
                      <span>Registration, login &amp; catalog browsing</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <Check className="mt-0.5 size-3.5 shrink-0 text-olive" aria-hidden="true" />
                      <span>Shopping cart with quantity updates (p. 1)</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <Check className="mt-0.5 size-3.5 shrink-0 text-olive" aria-hidden="true" />
                      <span>Responsive mobile &amp; desktop UI</span>
                    </li>
                  </ul>
                </div>
                <div className="rounded-[12px] border border-outline bg-ivory-high p-3.5">
                  <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-terracotta-fg">
                    Assumptions &amp; Open Decisions
                  </p>
                  <ul className="mt-2 space-y-1.5 text-[12.5px] text-ink-muted">
                    <li className="flex items-start gap-2">
                      <HelpCircle
                        className="mt-0.5 size-3.5 shrink-0 text-terracotta"
                        aria-hidden="true"
                      />
                      <span>Pending confirmation: payment gateway</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <Sparkles
                        className="mt-0.5 size-3.5 shrink-0 text-champagne"
                        aria-hidden="true"
                      />
                      <span>[AI-Recommended] Cloud hosting target</span>
                    </li>
                  </ul>
                </div>
              </div>
              <p className="font-mono text-[10.5px] text-ink-muted">
                SHA-256 snapshot verified · Non-destructive compare &amp; restore
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-end justify-between gap-2 border-b border-outline-soft pb-3">
                <div>
                  <p className="font-editorial text-[21px] font-medium text-ink">
                    Accountless Client Review
                  </p>
                  <p className="font-mono text-[11px] text-ink-muted">/review#&lt;share_token&gt;</p>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full bg-olive-bg px-2.5 py-0.5 text-[10px] font-semibold text-olive-fg">
                  <Clock className="size-3" aria-hidden="true" />
                  14-day link
                </span>
              </div>
              <div className="grid gap-2.5">
                <div className="rounded-[12px] border border-outline bg-ivory-high p-3.5">
                  <p className="text-[11px] font-semibold text-ink">Client Comment</p>
                  <p className="font-editorial mt-1 text-[14px] italic text-ink-muted">
                    &ldquo;Stripe works for launch checkout. Ready to approve once Phase 1 dates
                    are listed.&rdquo;
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-champagne/45 bg-champagne-soft/65 px-4 py-2.5">
                  <span className="text-[12px] font-medium text-ink">
                    Owner reply recorded · Brief updated to v4
                  </span>
                  <span className="rounded-full bg-olive-bg px-2.5 py-0.5 text-[10px] font-semibold text-olive-fg">
                    Ready to Approve
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export function LandingPage({ onEnterWorkspace }: LandingPageProps) {
  const {
    isConfigured,
    signInAsJudge,
    isSigningInAsJudge,
    error: authError,
    clearError,
  } = useAuth()
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false)
  const [openMenuId, setOpenMenuId] = useState<NavMenuId | null>(null)
  const [renderedMenuId, setRenderedMenuId] = useState<NavMenuId | null>(null)
  const [panelVisible, setPanelVisible] = useState(false)
  const [navHeightPx, setNavHeightPx] = useState<number>(56)
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)
  const [heroTime, setHeroTime] = useState(0)
  const [scrollProgress, setScrollProgress] = useState(0)
  const heroVideoRef = useRef<HTMLVideoElement | null>(null)
  const navShellRef = useRef<HTMLDivElement | null>(null)
  const headerBarRef = useRef<HTMLElement | null>(null)
  const panelContentRef = useRef<HTMLDivElement | null>(null)
  const closeMenuTimerRef = useRef<number | null>(null)
  const switchMenuTimerRef = useRef<number | null>(null)
  const unmountMenuTimerRef = useRef<number | null>(null)
  const rafRef = useRef<number | null>(null)
  const rafInnerRef = useRef<number | null>(null)

  const displayError = localError || authError
  const activeMenu = openMenuId ? NAV_MENUS.find((item) => item.id === openMenuId) ?? null : null
  const renderedMenu = renderedMenuId
    ? NAV_MENUS.find((item) => item.id === renderedMenuId) ?? null
    : null

  const activeChapterIdx = Math.max(
    0,
    HERO_CHAPTERS.findIndex((c) => heroTime >= c.startSec && heroTime < c.endSec),
  )
  const activeChapter = HERO_CHAPTERS[activeChapterIdx] ?? HERO_CHAPTERS[0]
  const isOverHero = scrollProgress < 0.72
  const isDarkNav = (isOverHero && activeChapter.tone === 'dark') || Boolean(activeMenu)
  const isDarkHeroStage = activeChapter.tone === 'dark'

  function clearMenuTimers() {
    if (closeMenuTimerRef.current !== null) {
      window.clearTimeout(closeMenuTimerRef.current)
      closeMenuTimerRef.current = null
    }
    if (switchMenuTimerRef.current !== null) {
      window.clearTimeout(switchMenuTimerRef.current)
      switchMenuTimerRef.current = null
    }
    if (unmountMenuTimerRef.current !== null) {
      window.clearTimeout(unmountMenuTimerRef.current)
      unmountMenuTimerRef.current = null
    }
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    if (rafInnerRef.current !== null) {
      window.cancelAnimationFrame(rafInnerRef.current)
      rafInnerRef.current = null
    }
  }

  function revealMeasuredPanel() {
    if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current)
    if (rafInnerRef.current !== null) window.cancelAnimationFrame(rafInnerRef.current)
    rafRef.current = window.requestAnimationFrame(() => {
      rafInnerRef.current = window.requestAnimationFrame(() => {
        const headerH = headerBarRef.current?.offsetHeight ?? 56
        const panelH = panelContentRef.current?.offsetHeight ?? 0
        setNavHeightPx(headerH + panelH)
        setPanelVisible(true)
        rafRef.current = null
        rafInnerRef.current = null
      })
    })
  }

  function closeNavMenuNow() {
    clearMenuTimers()
    const headerH = headerBarRef.current?.offsetHeight ?? 56
    setOpenMenuId(null)
    setPanelVisible(false)
    setNavHeightPx(headerH)
    unmountMenuTimerRef.current = window.setTimeout(() => {
      setRenderedMenuId(null)
      unmountMenuTimerRef.current = null
    }, 210)
  }

  function openNavMenu(id: NavMenuId) {
    if (closeMenuTimerRef.current !== null) {
      window.clearTimeout(closeMenuTimerRef.current)
      closeMenuTimerRef.current = null
    }
    if (unmountMenuTimerRef.current !== null) {
      window.clearTimeout(unmountMenuTimerRef.current)
      unmountMenuTimerRef.current = null
    }

    // Re-opening the same menu while it is collapsing or already open
    if (renderedMenuId === id) {
      if (switchMenuTimerRef.current !== null) {
        window.clearTimeout(switchMenuTimerRef.current)
        switchMenuTimerRef.current = null
      }
      setOpenMenuId(id)
      revealMeasuredPanel()
      return
    }

    // Switching horizontally between menus (Craft AnimatePresence mode="wait")
    if (renderedMenuId !== null && panelVisible) {
      if (switchMenuTimerRef.current !== null) {
        window.clearTimeout(switchMenuTimerRef.current)
        switchMenuTimerRef.current = null
      }
      setOpenMenuId(id)
      setPanelVisible(false)
      switchMenuTimerRef.current = window.setTimeout(() => {
        setRenderedMenuId(id)
        switchMenuTimerRef.current = null
        revealMeasuredPanel()
      }, 175)
      return
    }

    // Fresh open from collapsed pill
    clearMenuTimers()
    setOpenMenuId(id)
    setRenderedMenuId(id)
    setPanelVisible(false)
    revealMeasuredPanel()
  }

  function scheduleCloseNavMenu() {
    if (closeMenuTimerRef.current !== null) {
      window.clearTimeout(closeMenuTimerRef.current)
    }
    closeMenuTimerRef.current = window.setTimeout(() => {
      closeMenuTimerRef.current = null
      closeNavMenuNow()
    }, 150)
  }

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        closeNavMenuNow()
      }
    }
    function handlePointerDown(event: globalThis.MouseEvent) {
      if (navShellRef.current && !navShellRef.current.contains(event.target as Node)) {
        closeNavMenuNow()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    document.addEventListener('mousedown', handlePointerDown)

    let scrollRaf: number | null = null
    const updateScroll = () => {
      scrollRaf = null
      const vh = Math.max(1, window.innerHeight)
      const ratio = Math.min(1, Math.max(0, window.scrollY / vh))
      setScrollProgress(ratio)
    }
    const handleScroll = () => {
      if (scrollRaf === null) {
        scrollRaf = window.requestAnimationFrame(updateScroll)
      }
    }
    window.addEventListener('scroll', handleScroll, { passive: true })
    updateScroll()

    const revealNodes = Array.from(document.querySelectorAll<HTMLElement>('.br-reveal'))
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches

    const heroVideo = heroVideoRef.current
    if (heroVideo && prefersReduced) {
      heroVideo.pause()
    } else if (heroVideo) {
      void heroVideo.play().catch(() => {
        // Ignore autoplay rejection; poster remains visible.
      })
    }

    let observer: IntersectionObserver | null = null
    if (prefersReduced || typeof IntersectionObserver === 'undefined') {
      for (const node of revealNodes) {
        node.setAttribute('data-visible', 'true')
      }
    } else {
      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) {
              entry.target.setAttribute('data-visible', 'true')
              observer?.unobserve(entry.target)
            }
          }
        },
        { threshold: 0.12, rootMargin: '0px 0px -40px 0px' },
      )
      for (const node of revealNodes) {
        observer.observe(node)
      }
    }

    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('mousedown', handlePointerDown)
      window.removeEventListener('scroll', handleScroll)
      if (scrollRaf !== null) {
        window.cancelAnimationFrame(scrollRaf)
      }
      observer?.disconnect()
      clearMenuTimers()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function handleJudgeDemoClick() {
    setLocalError(null)
    clearError()
    const result = await signInAsJudge()
    if (!result.ok && result.error) {
      setLocalError(result.error)
    }
  }

  return (
    <div id="top" className="min-h-screen overflow-x-clip bg-cream text-ink">
      {/* Craft-Inspired Transparent Frosted Glass Floating Pill Navbar with Expanding Mega-Menu */}
      <div className="pointer-events-none fixed inset-x-0 top-0 z-40 px-3 pt-3 sm:px-5 sm:pt-4">
        <div
          ref={navShellRef}
          data-open={activeMenu ? 'true' : 'false'}
          data-tone={isDarkNav ? 'dark' : 'light'}
          style={{ '--br-nav-h': `${navHeightPx}px` } as CSSProperties}
          onMouseLeave={scheduleCloseNavMenu}
          onMouseEnter={() => {
            if (closeMenuTimerRef.current !== null) {
              window.clearTimeout(closeMenuTimerRef.current)
              closeMenuTimerRef.current = null
            }
          }}
          className="br-glass-nav pointer-events-auto relative mx-auto max-w-5xl overflow-hidden"
        >
          <header
            ref={headerBarRef}
            className="relative z-10 flex h-14 items-center justify-between gap-4 px-3 pl-3.5"
          >
            <a
              href="#top"
              onClick={closeNavMenuNow}
              className="flex shrink-0 items-center gap-2.5"
            >
              <BrandMark size="sm" />
              <span
                className={cn(
                  'text-[15px] font-semibold tracking-[-0.025em] transition-colors duration-500',
                  isDarkNav ? 'text-cream' : 'text-ink',
                )}
              >
                BriefReady
              </span>
            </a>

            <nav className="hidden items-center gap-6 md:flex" aria-label="Primary navigation">
              {NAV_MENUS.map((menu) => {
                const isOpen = openMenuId === menu.id
                const isVideoSyncedActive = isOverHero && !activeMenu && activeChapter.id === menu.id
                return (
                  <button
                    key={menu.id}
                    type="button"
                    aria-expanded={isOpen}
                    onMouseEnter={() => openNavMenu(menu.id)}
                    onFocus={() => openNavMenu(menu.id)}
                    onClick={() => {
                      if (openMenuId === menu.id) {
                        closeNavMenuNow()
                      } else {
                        openNavMenu(menu.id)
                      }
                    }}
                    className={cn(
                      'relative py-1 text-[13px] font-medium transition-colors duration-500',
                      isDarkNav
                        ? isVideoSyncedActive || isOpen
                          ? 'text-cream'
                          : 'text-cream/65 hover:text-cream'
                        : activeMenu
                          ? isOpen
                            ? 'text-ink'
                            : 'text-ink-muted/60 hover:text-ink'
                          : isVideoSyncedActive
                            ? 'text-ink'
                            : 'text-ink-muted hover:text-ink',
                    )}
                  >
                    {menu.label}
                    <span
                      className={cn(
                        'pointer-events-none absolute inset-x-0 -bottom-0.5 h-[1.5px] origin-center rounded-full transition-all duration-500',
                        isDarkNav ? 'bg-champagne' : 'bg-ink',
                        isVideoSyncedActive ? 'scale-x-100 opacity-90' : 'scale-x-0 opacity-0',
                      )}
                      aria-hidden="true"
                    />
                  </button>
                )
              })}
            </nav>

            <div className="hidden items-center gap-3 md:flex">
              {isConfigured ? (
                <button
                  type="button"
                  onClick={() => {
                    closeNavMenuNow()
                    setLocalError(null)
                    clearError()
                    setIsAuthModalOpen(true)
                  }}
                  className={cn(
                    'px-2 py-1 text-[13px] font-medium transition-colors duration-500',
                    isDarkNav
                      ? 'text-cream/90 hover:text-champagne'
                      : 'text-ink hover:text-terracotta',
                  )}
                >
                  Log in
                </button>
              ) : null}
              <button
                type="button"
                onClick={(e) => {
                  closeNavMenuNow()
                  onEnterWorkspace(e)
                }}
                className={cn(
                  'rounded-full px-4 py-2 text-[13px] font-medium shadow-[0_2px_10px_rgba(23,23,23,0.16)] transition-all duration-500',
                  isDarkNav
                    ? 'bg-champagne text-ink hover:bg-ivory'
                    : 'bg-primary text-ivory hover:bg-sidebar-surface',
                )}
              >
                Try BriefReady Free
              </button>
            </div>

            <button
              type="button"
              onClick={() => setIsMobileMenuOpen((prev) => !prev)}
              aria-label={isMobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={isMobileMenuOpen}
              className={cn(
                'inline-flex size-9 items-center justify-center rounded-full border transition-colors duration-500 md:hidden',
                isDarkNav
                  ? 'border-champagne/40 bg-sidebar/70 text-cream'
                  : 'border-outline bg-ivory text-ink',
              )}
            >
              {isMobileMenuOpen ? <X className="size-4" /> : <Menu className="size-4" />}
            </button>
          </header>

          {renderedMenu ? (
            <div
              ref={panelContentRef}
              key={renderedMenu.id}
              aria-hidden={!panelVisible}
              className={cn(
                'br-mega-content relative z-10 hidden border-t border-white/10 p-5 pt-4 md:grid md:grid-cols-12 md:gap-3.5',
                panelVisible ? 'opacity-100' : 'pointer-events-none opacity-0',
              )}
            >
              {/* Left 2 columns: 4 smoked-glass preview cards */}
              <div className="grid grid-cols-2 gap-3.5 md:col-span-8">
                {renderedMenu.cards.map((card) => {
                  const Icon = card.icon
                  return (
                    <a
                      key={card.title}
                      href={card.href}
                      onClick={closeNavMenuNow}
                      className="br-mega-card-hover group flex min-h-[104px] flex-col justify-between rounded-[16px] border border-white/10 bg-white/[0.06] p-4 shadow-[0_4px_18px_rgba(0,0,0,0.18)] hover:border-champagne/45 hover:bg-white/[0.11]"
                    >
                      <div className="flex items-center gap-2.5">
                        <Icon className="size-[18px] shrink-0 text-champagne" aria-hidden="true" />
                        <span className="text-[15px] font-semibold tracking-[-0.015em] text-cream">
                          {card.title}
                        </span>
                      </div>
                      <p className="mt-3 text-[12.5px] leading-snug text-cream/70">
                        {card.description}
                      </p>
                    </a>
                  )
                })}
              </div>

              {/* Right column: stacked smoked-glass action rows */}
              <div className="flex flex-col justify-between gap-2.5 md:col-span-4">
                {renderedMenu.quickLinks.map((item) => {
                  const Icon = item.icon
                  const rowClass =
                    'br-mega-card-hover flex w-full items-center justify-between gap-2.5 rounded-[14px] border border-white/10 bg-white/[0.05] px-4 py-2.5 text-left text-[13.5px] font-medium text-cream shadow-[0_2px_12px_rgba(0,0,0,0.16)] hover:border-champagne/45 hover:bg-white/[0.10]'

                  if (item.action === 'workspace') {
                    return (
                      <button
                        key={item.label}
                        type="button"
                        onClick={(e) => {
                          closeNavMenuNow()
                          onEnterWorkspace(e)
                        }}
                        className={rowClass}
                      >
                        <span className="inline-flex items-center gap-2.5">
                          <Icon className="size-4 shrink-0 text-cream/75" aria-hidden="true" />
                          <span>{item.label}</span>
                        </span>
                      </button>
                    )
                  }
                  if (item.action === 'judge') {
                    return (
                      <button
                        key={item.label}
                        type="button"
                        disabled={!isConfigured || isSigningInAsJudge}
                        onClick={() => {
                          closeNavMenuNow()
                          void handleJudgeDemoClick()
                        }}
                        className={cn(rowClass, 'disabled:opacity-50')}
                      >
                        <span className="inline-flex items-center gap-2.5">
                          <Icon className="size-4 shrink-0 text-champagne" aria-hidden="true" />
                          <span>{item.label}</span>
                        </span>
                      </button>
                    )
                  }
                  if (item.action === 'external') {
                    return (
                      <a
                        key={item.label}
                        href={item.href}
                        target="_blank"
                        rel="noreferrer"
                        onClick={closeNavMenuNow}
                        className={rowClass}
                      >
                        <span className="inline-flex items-center gap-2.5">
                          <Icon className="size-4 shrink-0 text-cream/75" aria-hidden="true" />
                          <span>{item.label}</span>
                        </span>
                        <ArrowUpRight className="size-3.5 text-cream/60" aria-hidden="true" />
                      </a>
                    )
                  }
                  return (
                    <a
                      key={item.label}
                      href={item.href}
                      onClick={closeNavMenuNow}
                      className={rowClass}
                    >
                      <span className="inline-flex items-center gap-2.5">
                        <Icon className="size-4 shrink-0 text-cream/75" aria-hidden="true" />
                        <span>{item.label}</span>
                      </span>
                    </a>
                  )
                })}
              </div>
            </div>
          ) : null}
        </div>

        {isMobileMenuOpen ? (
          <div className="pointer-events-auto mx-auto mt-2 max-w-5xl rounded-[20px] border border-champagne/25 bg-[#121211]/82 p-4 shadow-[0_12px_36px_rgba(0,0,0,0.28)] backdrop-blur-xl md:hidden">
            <nav className="flex flex-col gap-1" aria-label="Mobile navigation">
              {NAV_LINKS.map((link) => (
                <a
                  key={link.href}
                  href={link.href}
                  onClick={() => setIsMobileMenuOpen(false)}
                  className="rounded-[10px] px-3 py-2 text-[14px] font-medium text-cream/85 hover:bg-white/10 hover:text-cream"
                >
                  {link.label}
                </a>
              ))}
            </nav>
            <div className="mt-3 flex flex-col gap-2 border-t border-white/10 pt-3">
              {isConfigured ? (
                <button
                  type="button"
                  onClick={() => {
                    setIsMobileMenuOpen(false)
                    setLocalError(null)
                    clearError()
                    setIsAuthModalOpen(true)
                  }}
                  className="w-full rounded-full border border-white/20 bg-white/10 px-4 py-2.5 text-[13px] font-medium text-cream"
                >
                  Log in
                </button>
              ) : null}
              <button
                type="button"
                onClick={(e) => {
                  setIsMobileMenuOpen(false)
                  onEnterWorkspace(e)
                }}
                className="w-full rounded-full bg-champagne px-4 py-2.5 text-[13px] font-medium text-ink"
              >
                Try BriefReady Free
              </button>
            </div>
          </div>
        ) : null}
      </div>

      <main>
        {/* 1. Full-Screen Dynamic Video Hero Stage Synced Live with Navbar & Theme */}
        <section className="relative flex min-h-[100svh] w-full flex-col justify-center overflow-hidden bg-sidebar px-5 pb-28 pt-28 text-center sm:px-10 sm:pb-36 sm:pt-32">
          {/* Full-bleed H.264 looping editorial video with gentle scroll parallax */}
          <video
            ref={heroVideoRef}
            src="/landing/briefready-reel.mp4"
            poster="/landing/editorial-desk.jpg"
            autoPlay
            muted
            loop
            playsInline
            preload="auto"
            onTimeUpdate={(e) => setHeroTime(e.currentTarget.currentTime)}
            style={{
              transform: `translate3d(0, ${Math.round(scrollProgress * 64)}px, 0) scale(${(1 + scrollProgress * 0.06).toFixed(3)})`,
            }}
            className="pointer-events-none absolute inset-0 h-full w-full object-cover will-change-transform"
          />

          {/* Chapter-synced adaptive atmospheric scrim */}
          <div
            className={cn(
              'pointer-events-none absolute inset-0 transition-all duration-700 ease-[cubic-bezier(0.22,1,0.36,1)]',
              activeChapter.scrimClass,
            )}
            aria-hidden="true"
          />

          {/* Centered Hero Typography & CTAs morphing seamlessly between Light & Obsidian frames */}
          <div className="relative z-10 mx-auto my-auto max-w-4xl py-8">
            <h1
              className={cn(
                'font-editorial text-balance text-[44px] font-medium leading-[1.04] tracking-[-0.025em] transition-colors duration-700 sm:text-[62px] lg:text-[74px]',
                isDarkHeroStage ? 'text-cream' : 'text-ink',
              )}
            >
              Your space for{' '}
              <em
                key={activeChapter.accentWord}
                className={cn(
                  'br-fade-in inline-block font-normal italic transition-colors duration-700',
                  isDarkHeroStage ? 'text-champagne' : 'text-terracotta',
                )}
              >
                {activeChapter.accentWord}
              </em>{' '}
              briefs, cited specs, and calm <span className="whitespace-nowrap">sign-off</span>
            </h1>

            <p
              key={`sub-${activeChapter.id}`}
              className={cn(
                'br-fade-in mx-auto mt-5 max-w-2xl text-[15.5px] leading-[1.6] transition-colors duration-700 sm:text-[18px]',
                isDarkHeroStage ? 'text-cream/80' : 'text-ink/78',
              )}
            >
              {activeChapter.subtitle}
            </p>

            {displayError ? (
              <div
                role="alert"
                className="mx-auto mt-5 flex max-w-lg items-start gap-2.5 rounded-[12px] border border-crimson/30 bg-crimson-bg px-4 py-2.5 text-left text-[13px] text-crimson-fg shadow-md"
              >
                <AlertCircle className="mt-0.5 size-4 shrink-0 text-crimson" aria-hidden="true" />
                <span className="flex-1">{displayError}</span>
                <button
                  type="button"
                  aria-label="Dismiss error"
                  onClick={() => {
                    setLocalError(null)
                    clearError()
                  }}
                  className="text-crimson-fg/70 hover:text-crimson-fg"
                >
                  <X className="size-3.5" />
                </button>
              </div>
            ) : null}

            <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
              <button
                type="button"
                onClick={onEnterWorkspace}
                className={cn(
                  'rounded-full border px-6 py-3 text-[14px] font-semibold shadow-[0_8px_28px_rgba(23,23,23,0.14)] backdrop-blur-md transition-all duration-500 hover:-translate-y-0.5',
                  isDarkHeroStage
                    ? 'border-champagne/60 bg-champagne text-ink hover:bg-ivory'
                    : 'border-ivory bg-ivory/95 text-ink hover:bg-ivory',
                )}
              >
                Try BriefReady Free
              </button>
              {isConfigured ? (
                <button
                  type="button"
                  disabled={isSigningInAsJudge}
                  onClick={() => {
                    void handleJudgeDemoClick()
                  }}
                  className={cn(
                    'inline-flex items-center gap-2 rounded-full border px-5 py-3 text-[14px] font-medium shadow-[0_8px_24px_rgba(23,23,23,0.2)] transition-all duration-500 hover:-translate-y-0.5 disabled:opacity-60',
                    isDarkHeroStage
                      ? 'border-white/25 bg-white/12 text-cream backdrop-blur-md hover:bg-white/20'
                      : 'border-ink/15 bg-primary text-ivory hover:bg-sidebar-surface',
                  )}
                >
                  {isSigningInAsJudge ? (
                    <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
                  ) : (
                    <Sparkles className="size-4 text-champagne" aria-hidden="true" />
                  )}
                  <span>
                    {isSigningInAsJudge ? 'Opening Judge Demo...' : 'Continue as Judge'}
                  </span>
                </button>
              ) : null}
            </div>
          </div>
        </section>

        {/* Rising Interactive Workspace Sheet Overlapping Bottom Edge of Full-Screen Hero */}
        <div id="workspace-preview" className="relative z-20 -mt-20 px-3 sm:-mt-28 sm:px-5">
          <HeroPreviewFrame>
            <HeroAppWindow />
          </HeroPreviewFrame>
        </div>

        {/* Remaining Editorial Sections Wrapper */}
        <div className="px-3 pb-6 sm:px-5">

        {/* 2. Calm Editorial Value Anchor Band */}
        <section className="br-reveal mx-auto max-w-4xl px-4 py-16 text-center sm:py-20">
          <h2 className="font-editorial text-[34px] font-medium leading-[1.15] tracking-[-0.02em] text-ink sm:text-[46px]">
            BriefReady isn&rsquo;t just a prompt box, it&rsquo;s for{' '}
            <em className="italic font-normal text-terracotta">your</em> client projects.
          </h2>
          <AnimatedAnchorPillars />
        </section>

        {/* 3. "ANALYZE" Inset Soft Sage-Olive Showcase Sheet (Interactive Paper Sheets + Editorial Photo) */}
        <section
          id="analyze"
          className="br-reveal paper-grain mx-auto max-w-[1360px] overflow-hidden rounded-[28px] border border-[#CFD6C6] bg-[#E6EBE0] px-6 py-12 shadow-[0_8px_32px_rgba(23,23,23,0.04)] sm:px-12 sm:py-16"
        >
          <div className="grid items-center gap-12 lg:grid-cols-12">
            <InteractiveAnalyzeShowcase />

            {/* Right Editorial Column */}
            <div className="lg:col-span-5">
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-olive-fg">
                Analyze
              </p>
              <h2 className="font-editorial mt-3 text-[34px] font-medium leading-[1.12] tracking-[-0.02em] text-ink sm:text-[42px]">
                Read every attachment like a sharp partner
              </h2>
              <p className="mt-4 text-[15px] leading-[1.65] text-ink-muted">
                BriefReady pairs your typed notes with PDF and DOCX specs, checks every quote
                verbatim, and refuses to blur explicit requests with AI suggestions.
              </p>

              <button
                type="button"
                onClick={onEnterWorkspace}
                className="mt-6 rounded-full border border-ivory bg-ivory/90 px-5 py-2.5 text-[13px] font-semibold text-ink shadow-[0_4px_14px_rgba(23,23,23,0.08)] transition-colors hover:bg-ivory"
              >
                Try with a document
              </button>

              <div className="mt-9 grid grid-cols-2 gap-x-6 gap-y-5 border-t border-ink/10 pt-6">
                <div>
                  <p className="text-[13px] font-semibold text-ink">PDF &amp; DOCX</p>
                  <p className="mt-0.5 text-[12px] text-ink-muted">Up to 10 MB &amp; 200 pages</p>
                </div>
                <div>
                  <p className="text-[13px] font-semibold text-ink">Verbatim Quotes</p>
                  <p className="mt-0.5 text-[12px] text-ink-muted">Clickable page citations</p>
                </div>
                <div>
                  <p className="text-[13px] font-semibold text-ink">Conflict Alerts</p>
                  <p className="mt-0.5 text-[12px] text-ink-muted">Flags doc vs. prompt clashes</p>
                </div>
                <div>
                  <p className="text-[13px] font-semibold text-ink">Honest OCR Flag</p>
                  <p className="mt-0.5 text-[12px] text-ink-muted">Marks scans OCR_REQUIRED</p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Editorial Divider Statement (Mirroring Craft Quote Strip) */}
        <section className="mx-auto max-w-[1200px] px-4 py-16 sm:px-8 sm:py-20">
          <div className="flex flex-col gap-6 md:flex-row md:items-center md:justify-between">
            <p className="font-editorial max-w-2xl text-[26px] italic leading-[1.35] text-ink sm:text-[32px]">
              &ldquo;Every confirmed requirement stays tied to the exact line the client wrote —
              and every AI gap is labeled clearly.&rdquo;
            </p>
            <div className="flex shrink-0 items-center gap-4">
              <span className="hidden h-px w-20 bg-outline md:inline-block" aria-hidden="true" />
              <span className="font-mono text-[11px] uppercase tracking-[0.1em] text-ink-muted">
                Deterministic Grounding
              </span>
            </div>
          </div>
        </section>

        {/* 4. "STRUCTURE" Inset Warm Champagne-Sand Sheet (4 Tall Artifact Cards) */}
        <section
          id="structure"
          className="paper-grain mx-auto max-w-[1360px] rounded-[28px] border border-[#DDD0B6] bg-[#EFE6D5] px-6 py-12 shadow-[0_8px_32px_rgba(23,23,23,0.04)] sm:px-12 sm:py-16"
        >
          <div className="max-w-xl">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-terracotta-fg">
              Structure
            </p>
            <h2 className="font-editorial mt-3 text-[34px] font-medium leading-[1.12] tracking-[-0.02em] text-ink sm:text-[42px]">
              Turn raw discovery into living artifacts
            </h2>
            <p className="mt-3 text-[15px] leading-[1.6] text-ink-muted">
              Four synchronized views stay aligned whenever you answer questions, edit scope, or
              re-run analysis.
            </p>
          </div>

          <InteractiveStructureGrid />
        </section>

        {/* 5. "ALIGN" Three Tinted Tall Showcase Cards + Editorial Studio Photo */}
        <section id="align" className="mx-auto max-w-[1360px] px-2 py-20 sm:px-4 sm:py-24">
          <div className="br-reveal mx-auto max-w-2xl text-center">
            <h2 className="font-editorial text-[34px] font-medium leading-[1.12] tracking-[-0.02em] text-ink sm:text-[46px]">
              Collaboration that feels <em className="italic font-normal">effortless</em> for
              clients
            </h2>
            <p className="mt-3 text-[15px] text-ink-muted sm:text-[16px]">
              No sign-up walls, no overwritten Google Docs, and one clear approval trail.
            </p>
          </div>

          <InteractiveAlignShowcase />
        </section>

        {/* 6. Matte Obsidian Security & Architecture Card with Dark Editorial Texture */}
        <section
          id="security"
          className="br-reveal paper-grain relative mx-auto max-w-[1360px] overflow-hidden rounded-[28px] border border-sidebar-surface bg-sidebar px-6 py-14 text-sidebar-foreground shadow-[0_16px_48px_rgba(23,23,23,0.14)] sm:px-12 sm:py-16"
        >
          <img
            src="/landing/security-arch.jpg"
            alt=""
            aria-hidden="true"
            loading="lazy"
            className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-40"
          />
          <div
            className="pointer-events-none absolute inset-0 bg-gradient-to-br from-sidebar/90 via-sidebar/75 to-sidebar/88"
            aria-hidden="true"
          />
          <div className="relative z-10 flex flex-col justify-between gap-4 border-b border-white/10 pb-8 lg:flex-row lg:items-end">
            <div className="max-w-2xl">
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-champagne">
                Security &amp; Infrastructure
              </p>
              <h2 className="font-editorial mt-3 text-[32px] font-medium leading-[1.15] tracking-[-0.02em] text-cream sm:text-[42px]">
                Engineered for real client confidentiality
              </h2>
            </div>
            <p className="inline-flex items-center gap-2 font-mono text-[11.5px] text-sidebar-muted">
              <ShieldCheck className="size-4 text-champagne" aria-hidden="true" />
              React 19 · FastAPI · Supabase RLS
            </p>
          </div>

          <div className="relative z-10 mt-10 grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
            {SECURITY_ITEMS.map((item) => (
              <div
                key={item.index}
                className="rounded-[16px] border border-white/10 bg-sidebar/55 p-5 backdrop-blur-sm transition-colors hover:border-champagne/40"
              >
                <span className="font-mono text-[11px] text-champagne">{item.index}</span>
                <h3 className="mt-2.5 text-[15px] font-semibold text-cream">{item.title}</h3>
                <p className="mt-2 break-words text-[13px] leading-relaxed text-sidebar-muted">
                  {item.body}
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* 7. Craft-Style Soft Sage Closing CTA Banner */}
        <section className="mx-auto mt-6 max-w-[1360px] rounded-[28px] border border-[#D4DACD] bg-[#E8ECE3] px-6 py-12 sm:px-12 sm:py-14">
          <div className="flex flex-col items-start justify-between gap-6 md:flex-row md:items-center">
            <div>
              <h2 className="font-editorial text-[34px] font-medium leading-[1.1] tracking-[-0.02em] text-ink sm:text-[44px]">
                Let&rsquo;s get <em className="italic font-normal">aligned.</em>
              </h2>
              <p className="mt-2 text-[15px] text-ink-muted">
                Start drafting anonymously with zero sign-up — or launch the ShopEase Judge Demo.
              </p>
            </div>
            <div className="flex w-full flex-col gap-2.5 sm:w-auto sm:min-w-[230px]">
              <button
                type="button"
                onClick={onEnterWorkspace}
                className="w-full rounded-full border border-ivory bg-ivory px-6 py-3 text-[13.5px] font-semibold text-ink shadow-[0_4px_16px_rgba(23,23,23,0.08)] transition-transform hover:-translate-y-0.5"
              >
                Open Workspace Free
              </button>
              {isConfigured ? (
                <button
                  type="button"
                  disabled={isSigningInAsJudge}
                  onClick={() => {
                    void handleJudgeDemoClick()
                  }}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-full bg-primary px-6 py-3 text-[13.5px] font-medium text-ivory transition-transform hover:-translate-y-0.5 hover:bg-sidebar-surface disabled:opacity-60"
                >
                  {isSigningInAsJudge ? (
                    <Loader2 className="size-3.5 animate-spin text-champagne" aria-hidden="true" />
                  ) : (
                    <Sparkles className="size-3.5 text-champagne" aria-hidden="true" />
                  )}
                  <span>
                    {isSigningInAsJudge ? 'Opening Judge Demo...' : 'Continue as Judge'}
                  </span>
                </button>
              ) : null}
            </div>
          </div>
        </section>
        </div>
      </main>

      {/* Craft-Style Inset Matte-Black Rounded Footer */}
      <div className="px-3 pb-4 pt-2 sm:px-5 sm:pb-6">
        <footer className="mx-auto max-w-[1360px] rounded-[28px] bg-sidebar px-6 py-12 text-sidebar-foreground sm:px-12">
          <div className="grid gap-10 md:grid-cols-12">
            <div className="md:col-span-4">
              <div className="flex items-center gap-2.5">
                <BrandMark size="sm" />
                <span className="text-[16px] font-semibold tracking-[-0.02em] text-cream">
                  BriefReady
                </span>
              </div>
              <p className="font-editorial mt-4 max-w-xs text-[17px] italic leading-relaxed text-sidebar-muted">
                Editorial scoping, verifiable PDF citations, and calm client sign-off.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-8 sm:grid-cols-3 md:col-span-8">
              <div>
                <p className="border-b border-sidebar-surface pb-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-champagne">
                  Product
                </p>
                <ul className="mt-3 space-y-2 text-[13px] text-sidebar-muted">
                  <li>
                    <a href="#analyze" className="hover:text-cream">
                      Document Intelligence
                    </a>
                  </li>
                  <li>
                    <a href="#structure" className="hover:text-cream">
                      Brief &amp; Versions
                    </a>
                  </li>
                  <li>
                    <a href="#align" className="hover:text-cream">
                      Client Review Portal
                    </a>
                  </li>
                </ul>
              </div>

              <div>
                <p className="border-b border-sidebar-surface pb-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-champagne">
                  Architecture
                </p>
                <ul className="mt-3 space-y-2 text-[13px] text-sidebar-muted">
                  <li>
                    <a href="#security" className="hover:text-cream">
                      PostgreSQL RLS
                    </a>
                  </li>
                  <li>
                    <a href="#security" className="hover:text-cream">
                      Private Storage
                    </a>
                  </li>
                  <li>
                    <a href="#security" className="hover:text-cream">
                      Token Isolation
                    </a>
                  </li>
                </ul>
              </div>

              <div>
                <p className="border-b border-sidebar-surface pb-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-champagne">
                  Start
                </p>
                <ul className="mt-3 space-y-2 text-[13px] text-sidebar-muted">
                  <li>
                    <button
                      type="button"
                      onClick={onEnterWorkspace}
                      className="hover:text-cream"
                    >
                      Open Workspace
                    </button>
                  </li>
                  <li>
                    <a
                      href="https://github.com/sazzitt/BriefReady"
                      target="_blank"
                      rel="noreferrer"
                      className="hover:text-cream"
                    >
                      GitHub Repository
                    </a>
                  </li>
                </ul>
              </div>
            </div>
          </div>

          <div className="mt-10 flex flex-col justify-between gap-3 border-t border-sidebar-surface pt-6 text-[11.5px] text-sidebar-muted sm:flex-row sm:items-center">
            <span>BriefReady · Luxury Black &amp; Cream Editorial Workspace</span>
            <span>
              Scanned/image-only PDFs are not OCR-processed and are flagged{' '}
              <span className="font-mono text-champagne">OCR_REQUIRED</span>.
            </span>
          </div>
        </footer>
      </div>

      <AuthModal isOpen={isAuthModalOpen} onClose={() => setIsAuthModalOpen(false)} />
    </div>
  )
}
