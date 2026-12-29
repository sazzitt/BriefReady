import { useEffect, useState } from 'react'

type PillarKind = 'documents' | 'requirements' | 'briefs' | 'history' | 'signoff'

interface PillarItem {
  id: PillarKind
  label: string
  href: string
}

const PILLARS: readonly PillarItem[] = [
  { id: 'documents', label: 'Documents', href: '#analyze' },
  { id: 'requirements', label: 'Requirements', href: '#analyze' },
  { id: 'briefs', label: 'Project Briefs', href: '#structure' },
  { id: 'history', label: 'Version History', href: '#structure' },
  { id: 'signoff', label: 'Client Sign-Off', href: '#align' },
]

function PillarGlyph({ kind }: { kind: PillarKind }) {
  switch (kind) {
    case 'documents':
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="br-pillar-svg size-6"
          aria-hidden="true"
        >
          {/* Tray stays anchored */}
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
          {/* Arrow lifts smoothly out of the tray */}
          <g className="br-pillar-upload-arrow">
            <path d="m17 8-5-5-5 5" />
            <path d="M12 3v12" />
          </g>
        </svg>
      )
    case 'requirements':
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="br-pillar-svg size-6"
          aria-hidden="true"
        >
          {/* Document frame stays calm */}
          <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
          <path d="M14 2v4a2 2 0 0 0 2 2h4" />
          {/* Magnifier lens scans across the document */}
          <g className="br-pillar-lens">
            <circle cx="11.5" cy="14.5" r="2.5" />
            <path d="M13.3 16.3 15 18" />
          </g>
        </svg>
      )
    case 'briefs':
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="br-pillar-svg size-6"
          aria-hidden="true"
        >
          <path d="M14 2v4a2 2 0 0 0 2 2h4" />
          <path d="M4 22h14a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v4" />
          {/* Checkmark draws itself in */}
          <path
            d="m3 15 2 2 4-4"
            pathLength="100"
            className="br-pillar-check"
          />
        </svg>
      )
    case 'history':
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="br-pillar-svg size-6"
          aria-hidden="true"
        >
          {/* Rewind ring rotates counter-clockwise */}
          <g className="br-pillar-rewind">
            <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
            <path d="M3 3v5h5" />
          </g>
          {/* Clock hands tick gently */}
          <path d="M12 7v5" />
          <path d="M12 12l4 2" className="br-pillar-hand" />
        </svg>
      )
    case 'signoff':
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="br-pillar-svg size-6"
          aria-hidden="true"
        >
          <g className="br-pillar-bubble">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            <path d="M8 8.5h8" pathLength="100" className="br-pillar-line br-pillar-line-1" />
            <path d="M8 12h6" pathLength="100" className="br-pillar-line br-pillar-line-2" />
          </g>
        </svg>
      )
  }
}

export function AnimatedAnchorPillars() {
  const [activeIndex, setActiveIndex] = useState(0)
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null)

  useEffect(() => {
    if (
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    ) {
      return
    }
    if (hoveredIndex !== null) {
      return
    }
    const timer = window.setInterval(() => {
      setActiveIndex((prev) => (prev + 1) % PILLARS.length)
    }, 2000)
    return () => window.clearInterval(timer)
  }, [hoveredIndex])

  const highlightedIndex = hoveredIndex ?? activeIndex

  return (
    <nav
      aria-label="BriefReady workflow pillars"
      className="mt-10 flex flex-wrap items-center justify-center gap-x-6 gap-y-5 sm:gap-x-10"
    >
      {PILLARS.map((item, idx) => {
        const isActive = highlightedIndex === idx
        return (
          <a
            key={item.id}
            href={item.href}
            data-active={isActive ? 'true' : 'false'}
            onMouseEnter={() => setHoveredIndex(idx)}
            onMouseLeave={() => setHoveredIndex(null)}
            onFocus={() => setHoveredIndex(idx)}
            onBlur={() => setHoveredIndex(null)}
            className="br-pillar-item group relative flex min-w-[92px] flex-col items-center gap-2.5 rounded-[16px] px-3.5 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-champagne/70"
          >
            <span className="br-pillar-icon-wrap relative flex size-11 items-center justify-center rounded-full">
              <PillarGlyph kind={item.id} />
            </span>
            <span className="br-pillar-label text-[12.5px] font-medium tracking-[-0.005em]">
              {item.label}
            </span>
            <span className="br-pillar-rule h-[1.5px] w-6 rounded-full" aria-hidden="true" />
          </a>
        )
      })}
    </nav>
  )
}
