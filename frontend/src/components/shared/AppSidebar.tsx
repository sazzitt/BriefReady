import {
  CheckSquare,
  FileCheck2,
  FileText,
  HelpCircle,
  LayoutDashboard,
  ListChecks,
  X,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

interface NavItem {
  id: string
  label: string
  icon: typeof FileText
  active?: boolean
}

const NAV_ITEMS: NavItem[] = [
  {
    id: 'request-input',
    label: 'Project Request',
    icon: FileText,
    active: true,
  },
  {
    id: 'results-dashboard',
    label: 'Results Dashboard',
    icon: LayoutDashboard,
  },
  {
    id: 'project-brief',
    label: 'Project Brief',
    icon: FileCheck2,
  },
  {
    id: 'deliverables-checklist',
    label: 'Deliverables Checklist',
    icon: CheckSquare,
  },
  {
    id: 'clarification-questions',
    label: 'Clarification Questions',
    icon: HelpCircle,
  },
]

interface AppSidebarProps {
  isMobileOpen?: boolean
  onCloseMobile?: () => void
}

function SidebarContent({ onCloseMobile }: { onCloseMobile?: () => void }) {
  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-14 items-center justify-between border-b border-sidebar-border px-4">
        <div className="flex items-center gap-2.5">
          <div className="flex size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground shadow-xs">
            <ListChecks className="size-4" aria-hidden="true" />
          </div>
          <span className="text-base font-semibold tracking-tight">
            BriefReady
          </span>
        </div>
        {onCloseMobile ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="md:hidden"
          >
            <X className="size-4" aria-hidden="true" />
          </Button>
        ) : null}
      </div>

      <nav aria-label="Workspace navigation" className="flex-1 px-3 py-4">
        <ul className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            return (
              <li key={item.id}>
                <button
                  type="button"
                  aria-current={item.active ? 'page' : undefined}
                  className={cn(
                    'flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm transition-colors',
                    item.active
                      ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground shadow-2xs ring-1 ring-sidebar-border'
                      : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground'
                  )}
                >
                  <Icon
                    className={cn(
                      'size-4 shrink-0',
                      item.active
                        ? 'text-sidebar-primary'
                        : 'text-muted-foreground'
                    )}
                    aria-hidden="true"
                  />
                  <span className="truncate">{item.label}</span>
                </button>
              </li>
            )
          })}
        </ul>
      </nav>
    </div>
  )
}

export function AppSidebar({
  isMobileOpen = false,
  onCloseMobile,
}: AppSidebarProps) {
  return (
    <>
      <aside className="hidden w-64 shrink-0 border-r border-sidebar-border md:block">
        <div className="sticky top-0 h-screen">
          <SidebarContent />
        </div>
      </aside>

      {isMobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile workspace navigation"
        >
          <div
            className="fixed inset-0 bg-foreground/20 backdrop-blur-[1px]"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 h-full w-72 max-w-[85vw] border-r border-sidebar-border shadow-lg">
            <SidebarContent onCloseMobile={onCloseMobile} />
          </aside>
        </div>
      ) : null}
    </>
  )
}
