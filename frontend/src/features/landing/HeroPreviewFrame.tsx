import { useEffect, useRef, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

interface HeroPreviewFrameProps {
  children: ReactNode
  className?: string
}

export function HeroPreviewFrame({ children, className }: HeroPreviewFrameProps) {
  const sheetRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const node = sheetRef.current
    if (!node) return

    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      node.style.transform = ''
      node.setAttribute('data-scroll-progress', '1.00')
      return
    }

    let rafId = 0

    const applyTransform = () => {
      rafId = 0
      const travel = Math.max(420, window.innerHeight * 0.72)
      const raw = Math.min(1, Math.max(0, window.scrollY / travel))
      const eased = 1 - Math.pow(1 - raw, 3)

      const y = 10 - eased * 102
      const scale = 0.962 + eased * 0.038
      const rx = (1 - eased) * 4.5

      node.style.transform = `translate3d(0, ${y.toFixed(2)}px, 0) scale(${scale.toFixed(4)}) rotateX(${rx.toFixed(2)}deg)`
      node.setAttribute('data-scroll-progress', raw.toFixed(2))
    }

    const scheduleUpdate = () => {
      if (rafId !== 0) return
      rafId = window.requestAnimationFrame(applyTransform)
    }

    applyTransform()
    window.addEventListener('scroll', scheduleUpdate, { passive: true })
    window.addEventListener('resize', scheduleUpdate, { passive: true })

    return () => {
      window.removeEventListener('scroll', scheduleUpdate)
      window.removeEventListener('resize', scheduleUpdate)
      if (rafId !== 0) {
        window.cancelAnimationFrame(rafId)
      }
    }
  }, [])

  return (
    <div className={cn('br-hero-preview-stage', className)}>
      <div
        ref={sheetRef}
        className="br-hero-preview-sheet"
        data-scroll-progress="0.00"
      >
        {children}
      </div>
    </div>
  )
}
