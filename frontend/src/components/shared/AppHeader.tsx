import { Menu } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface AppHeaderProps {
  isMobileNavOpen: boolean
  onOpenMobileNav: () => void
}

export function AppHeader({
  isMobileNavOpen,
  onOpenMobileNav,
}: AppHeaderProps) {
  return (
    <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between border-b border-border bg-background/95 px-4 backdrop-blur-xs sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          aria-expanded={isMobileNavOpen}
          className="md:hidden"
        >
          <Menu className="size-4" aria-hidden="true" />
        </Button>
        <div className="flex min-w-0 items-center gap-2 text-sm">
          <span className="font-semibold tracking-tight text-foreground md:hidden">
            BriefReady
          </span>
          <span className="text-muted-foreground md:hidden" aria-hidden="true">
            /
          </span>
          <span className="truncate font-medium text-muted-foreground">
            Project Workspace
          </span>
        </div>
      </div>

      <span className="hidden rounded-md border border-border bg-muted/50 px-2.5 py-1 text-xs font-medium text-muted-foreground sm:inline-flex">
        BriefReady Workspace
      </span>
    </header>
  )
}
