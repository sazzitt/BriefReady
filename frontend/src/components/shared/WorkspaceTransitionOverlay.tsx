import { BrandMark } from '@/components/shared/BrandMark'

export type WorkspaceTransitionPhase = 'idle' | 'expanding' | 'holding' | 'fading'

export interface WorkspaceTransitionOrigin {
  x: number
  y: number
  radius: number
}

interface WorkspaceTransitionOverlayProps {
  phase: WorkspaceTransitionPhase
  origin: WorkspaceTransitionOrigin
}

export function WorkspaceTransitionOverlay({
  phase,
  origin,
}: WorkspaceTransitionOverlayProps) {
  if (phase === 'idle') {
    return null
  }

  const isExpanded = phase !== 'expanding'
  const clipPath = isExpanded
    ? `circle(${origin.radius}px at ${origin.x}px ${origin.y}px)`
    : `circle(0px at ${origin.x}px ${origin.y}px)`

  return (
    <div
      aria-hidden="true"
      className="pointer-events-auto fixed inset-0 z-[100] flex items-center justify-center bg-sidebar transition-[clip-path,opacity] will-change-[clip-path,opacity]"
      style={{
        clipPath,
        opacity: phase === 'fading' ? 0 : 1,
        transitionDuration: phase === 'fading' ? '380ms' : '540ms',
        transitionTimingFunction:
          phase === 'fading'
            ? 'cubic-bezier(0.4, 0, 0.2, 1)'
            : 'cubic-bezier(0.22, 1, 0.36, 1)',
      }}
    >
      <div className="br-transition-logo flex flex-col items-center gap-4 text-center">
        <div className="scale-125">
          <BrandMark size="md" />
        </div>
        <div className="flex flex-col items-center">
          <span className="font-editorial text-[34px] font-medium tracking-[-0.02em] text-cream sm:text-[40px]">
            BriefReady
          </span>
          <span className="br-transition-rule mt-2 h-px w-24 bg-champagne/80" />
          <span className="mt-2.5 font-mono text-[10.5px] uppercase tracking-[0.22em] text-sidebar-muted">
            Opening Workspace
          </span>
        </div>
      </div>
    </div>
  )
}
