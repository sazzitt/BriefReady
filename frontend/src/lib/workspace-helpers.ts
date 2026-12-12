import type {
  DocumentSummary,
  PersistedBrief,
  PersistedClarificationItem,
  PersistedDeliverableItem,
  ProjectBrief,
  ProjectSummary,
  ProjectWorkspace,
} from '../types/briefready.ts'

export type WorkspaceSectionId =
  | 'request-input'
  | 'results-dashboard'
  | 'project-brief'
  | 'deliverables-checklist'
  | 'clarification-questions'

export interface WorkspaceMetrics {
  requirementsCount: number
  openClarificationsCount: number
  totalClarificationsCount: number
  completedDeliverablesCount: number
  totalDeliverablesCount: number
}

export function computeWorkspaceMetrics(
  workspace: ProjectWorkspace | null,
): WorkspaceMetrics {
  if (!workspace) {
    return {
      requirementsCount: 0,
      openClarificationsCount: 0,
      totalClarificationsCount: 0,
      completedDeliverablesCount: 0,
      totalDeliverablesCount: 0,
    }
  }

  return {
    requirementsCount: workspace.current_analysis_run?.analysis.total_requirements ?? 0,
    openClarificationsCount: workspace.clarifications.filter((item) => !item.answered).length,
    totalClarificationsCount: workspace.clarifications.length,
    completedDeliverablesCount: workspace.deliverables.filter((item) => item.completed).length,
    totalDeliverablesCount: workspace.deliverables.length,
  }
}

export function upsertProjectSummary(
  projects: ProjectSummary[],
  summary: ProjectSummary,
): ProjectSummary[] {
  const withoutExisting = projects.filter((item) => item.id !== summary.id)
  return [summary, ...withoutExisting]
}

export function applyUpdatedClarification(
  workspace: ProjectWorkspace,
  updated: PersistedClarificationItem,
): ProjectWorkspace {
  return {
    ...workspace,
    clarifications: workspace.clarifications.map((item) =>
      item.db_id === updated.db_id ? updated : item,
    ),
  }
}

export function applyUpdatedBrief(
  workspace: ProjectWorkspace,
  brief: PersistedBrief,
): ProjectWorkspace {
  return {
    ...workspace,
    project: {
      ...workspace.project,
      title: brief.brief.title,
    },
    current_brief: brief,
  }
}

export function applyUpdatedDeliverable(
  workspace: ProjectWorkspace,
  updated: PersistedDeliverableItem,
): ProjectWorkspace {
  return {
    ...workspace,
    deliverables: workspace.deliverables.map((item) =>
      item.db_id === updated.db_id ? updated : item,
    ),
  }
}

export function applyUpdatedDocuments(
  workspace: ProjectWorkspace,
  documents: DocumentSummary[],
): ProjectWorkspace {
  return {
    ...workspace,
    documents,
  }
}

export function splitLinesToList(raw: string): string[] {
  return raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
}

export function formatBriefAsMarkdown(brief: ProjectBrief): string {
  const renderSection = (heading: string, items: string[]): string => {
    if (items.length === 0) {
      return `## ${heading}\n- None specified\n`
    }
    return `## ${heading}\n${items.map((item) => `- ${item}`).join('\n')}\n`
  }

  return [
    `# ${brief.title}`,
    '',
    brief.summary,
    '',
    renderSection('Objectives', brief.objectives),
    renderSection('In Scope', brief.scope_in),
    renderSection('Out of Scope', brief.scope_out),
    renderSection('Target Users', brief.target_users),
    renderSection('Constraints', brief.constraints),
    renderSection('Assumptions', brief.assumptions),
  ].join('\n')
}
