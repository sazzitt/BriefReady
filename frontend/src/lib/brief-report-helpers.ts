import type {
  DocumentSummary,
  PersistedClarificationItem,
  PersistedDeliverableItem,
  ProjectBrief,
  ProjectWorkspace,
  RequirementItem,
} from '../types/briefready.ts'

export interface ProjectTypeSummary {
  projectType: string
  platforms: string[]
  evaluatedCategories: string[]
}

export interface SourceEvidenceEntry {
  reqId: string
  title: string
  originLabel: string
  quote: string
  documentId: string | null
  sourcePage: number | null
}

export interface StructuredProjectBriefReport {
  projectOverview: {
    summary: string
    objectives: string[]
  }
  projectTypeAndPlatform: ProjectTypeSummary
  userProvidedRequirements: RequirementItem[]
  documentExtractedRequirements: RequirementItem[]
  consolidatedFunctionalRequirements: string[]
  nonFunctionalRequirements: string[]
  aiRecommendedRequirements: RequirementItem[]
  aiRecommendedNotes: string[]
  userRolesAndWorkflows: string[]
  technicalConsiderations: string[]
  missingDecisions: {
    unresolvedRequirements: RequirementItem[]
    clarifications: PersistedClarificationItem[]
    assumptions: string[]
  }
  risksDependenciesAndConstraints: {
    conflicts: RequirementItem[]
    constraints: string[]
    excludedDocumentWarnings: DocumentSummary[]
  }
  deliverablesAndAcceptanceCriteria: PersistedDeliverableItem[]
  sourceEvidenceReferences: SourceEvidenceEntry[]
}

const NFR_CATEGORIES = new Set([
  'Security & Privacy',
  'Performance & Reliability',
  'Accessibility',
  'Responsive Design',
  'Testing & Deployment',
  'Input Validation & Error Handling',
])

const TECH_CATEGORIES = new Set([
  'Data Storage & Database',
  'API Integrations',
  'Authentication & Authorization',
  'Mobile Offline, Device Permissions & Store Compliance',
  'AI Safety, Grounding & Latency Controls',
])

/** Infers project classification and target platforms cleanly from request, context, and requirements. */
export function inferProjectTypeSummary(workspace?: ProjectWorkspace | null): ProjectTypeSummary {
  if (!workspace) {
    return {
      projectType: 'Software Project',
      platforms: ['Web'],
      evaluatedCategories: [],
    }
  }

  const reqText = (workspace.current_analysis_run?.analysis.requirements ?? [])
    .map((r) => `${r.title} ${r.description}`)
    .join(' ')
  const docNames = (workspace.documents ?? []).map((d) => d.filename).join(' ')
  const haystack = `${workspace.project.original_text} ${workspace.project.project_context ?? ''} ${reqText} ${docNames}`.toLowerCase()

  const platforms: string[] = []
  if (/\bandroid\b/.test(haystack)) platforms.push('Android')
  if (/\bios\b|\biphone\b|\bipad\b/.test(haystack)) platforms.push('iOS')
  if (/\bmobile app|\breact native\b|\bflutter\b/.test(haystack) && platforms.length === 0) {
    platforms.push('Android', 'iOS')
  }
  if (/\bweb\b|\bsaas\b|\bbrowser\b|\bportal\b|\bdashboard\b|\bwebsite\b/.test(haystack)) {
    platforms.push('Web')
  }
  if (platforms.length === 0) platforms.push('Web')

  const isMobile = platforms.includes('Android') || platforms.includes('iOS')
  const isEcommerce = /\be-?commerce\b|\bshopping cart\b|\bcheckout\b|\bstorefront\b|\bshopify\b/.test(haystack)
  const isAi = /\bai[- ]powered\b|\bllm\b|\bchatbot\b|\bmachine learning\b|\bgroq\b|\bopenai\b/.test(haystack)
  const isManagement = /\bmanagement\b|\bcrm\b|\berp\b|\badmin\b|\bportal\b|\bonboarding\b|\bworkflow\b/.test(haystack)
  const isWebsite = /\bportfolio\b|\blanding page\b|\bbrochure\b|\bmarketing site\b|\bstatic site\b/.test(haystack) && !isMobile && !isEcommerce && !isManagement

  let projectType = 'Web Application'
  if (isMobile && platforms.includes('Web')) projectType = 'Cross-Platform Mobile & Web Application'
  else if (platforms.includes('Android') && !platforms.includes('iOS')) projectType = 'Android Mobile Application'
  else if (platforms.includes('iOS') && !platforms.includes('Android')) projectType = 'iOS Mobile Application'
  else if (isMobile) projectType = 'Mobile Application'
  else if (isEcommerce) projectType = 'E-Commerce Platform'
  else if (isAi) projectType = 'AI-Powered Application'
  else if (isWebsite) projectType = 'Website'
  else if (isManagement) projectType = 'Management System / Web Application'

  const evaluatedCategories = Array.from(
    new Set(
      (workspace.current_analysis_run?.analysis.requirements ?? [])
        .map((r) => r.category)
        .filter((cat): cat is string => Boolean(cat && cat.trim())),
    ),
  )

  return { projectType, platforms, evaluatedCategories }
}

/** Synthesizes all 13 structured project brief sections from persisted workspace state. */
export function buildStructuredProjectBriefReport(
  brief: ProjectBrief,
  workspace?: ProjectWorkspace | null,
): StructuredProjectBriefReport {
  const requirements = workspace?.current_analysis_run?.analysis.requirements ?? []
  const clarifications = workspace?.clarifications ?? []
  const deliverables = workspace?.deliverables ?? []
  const documents = workspace?.documents ?? []

  const userProvidedRequirements = requirements.filter((r) => {
    const isAi = Boolean(r.is_inferred) || r.source_type === 'AI_INFERRED' || r.status === 'MISSING'
    const isDoc = Boolean(r.source_document_id) || r.source_type === 'DOCUMENT'
    return !isAi && !isDoc
  })

  const documentExtractedRequirements = requirements.filter(
    (r) => Boolean(r.source_document_id) || r.source_type === 'DOCUMENT',
  )

  const aiRecommendedRequirements = requirements.filter(
    (r) => Boolean(r.is_inferred) || r.source_type === 'AI_INFERRED',
  )

  const aiRecommendedTitlesLower = aiRecommendedRequirements
    .map((r) => r.title.trim().toLowerCase())
    .filter((t) => t.length > 0)
  const aiRecommendedNotes = brief.assumptions.filter((item) => {
    const lowered = item.toLowerCase()
    if (!lowered.includes('[ai-recommended')) return false
    return !aiRecommendedTitlesLower.some((title) => lowered.includes(title))
  })

  const functionalFromReqs = requirements
    .filter(
      (r) =>
        !r.is_inferred &&
        r.source_type !== 'AI_INFERRED' &&
        r.status !== 'MISSING' &&
        !NFR_CATEGORIES.has(r.category ?? ''),
    )
    .map((r) => `[${r.id}] ${r.title}: ${r.description}`)

  const consolidatedFunctionalRequirements =
    functionalFromReqs.length > 0 ? functionalFromReqs : [...brief.scope_in]

  const nfrFromReqs = requirements
    .filter(
      (r) =>
        !r.is_inferred &&
        r.source_type !== 'AI_INFERRED' &&
        NFR_CATEGORIES.has(r.category ?? ''),
    )
    .map((r) => `[${r.id}] ${r.title}: ${r.description}`)

  const nonFunctionalRequirements = Array.from(new Set([...nfrFromReqs, ...brief.constraints]))

  const roleReqs = requirements
    .filter(
      (r) =>
        !r.is_inferred &&
        (r.category === 'User Roles & Permissions' || r.category === 'Core Workflows'),
    )
    .map((r) => `[${r.id}] ${r.title}: ${r.description}`)
  const userRolesAndWorkflows = Array.from(new Set([...brief.target_users, ...roleReqs]))

  const technicalConsiderations = requirements
    .filter(
      (r) =>
        !r.is_inferred &&
        r.source_type !== 'AI_INFERRED' &&
        TECH_CATEGORIES.has(r.category ?? ''),
    )
    .map((r) => `[${r.id}] ${r.title}: ${r.description}`)

  const conflicts = requirements.filter(
    (r) => r.category === 'Conflict' || r.description.toLowerCase().includes('conflict'),
  )

  const unresolvedRequirements = requirements.filter(
    (r) => (r.status === 'UNCLEAR' || r.status === 'MISSING') && !r.is_inferred && r.source_type !== 'AI_INFERRED',
  )

  const remainingAssumptions = brief.assumptions.filter(
    (item) => !item.toLowerCase().includes('[ai-recommended'),
  )

  const excludedDocumentWarnings = documents.filter(
    (d) =>
      d.extraction_status === 'OCR_REQUIRED' ||
      d.extraction_status === 'FAILED' ||
      d.extraction_status === 'UNSUPPORTED',
  )

  const sourceEvidenceReferences: SourceEvidenceEntry[] = requirements
    .filter((r) => Boolean(r.source_text))
    .map((r) => ({
      reqId: r.id,
      title: r.title,
      originLabel: r.source_label || (r.source_document_id ? 'Uploaded Document' : 'Client Request'),
      quote: r.source_text ?? '',
      documentId: r.source_document_id ?? null,
      sourcePage: r.source_page ?? null,
    }))

  return {
    projectOverview: {
      summary: brief.summary,
      objectives: [...brief.objectives],
    },
    projectTypeAndPlatform: inferProjectTypeSummary(workspace),
    userProvidedRequirements,
    documentExtractedRequirements,
    consolidatedFunctionalRequirements,
    nonFunctionalRequirements,
    aiRecommendedRequirements,
    aiRecommendedNotes,
    userRolesAndWorkflows,
    technicalConsiderations,
    missingDecisions: {
      unresolvedRequirements,
      clarifications,
      assumptions: remainingAssumptions,
    },
    risksDependenciesAndConstraints: {
      conflicts,
      constraints: [...brief.constraints],
      excludedDocumentWarnings,
    },
    deliverablesAndAcceptanceCriteria: deliverables,
    sourceEvidenceReferences,
  }
}

/** Exports either compact core brief or full 13-section multi-source Markdown report. */
export function formatStructuredBriefAsMarkdown(
  brief: ProjectBrief,
  workspace?: ProjectWorkspace | null,
): string {
  const renderSection = (heading: string, items: string[]): string => {
    if (items.length === 0) {
      return `## ${heading}\n- None specified\n`
    }
    return `## ${heading}\n${items.map((item) => `- ${item}`).join('\n')}\n`
  }

  if (!workspace) {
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

  const report = buildStructuredProjectBriefReport(brief, workspace)
  const docLines = report.documentExtractedRequirements.map(
    (r) => `[${r.id}] (${r.status} · ${r.source_label || 'Document'}) ${r.title}: ${r.description}`,
  )
  const userLines = report.userProvidedRequirements.map(
    (r) => `[${r.id}] (${r.status}) ${r.title}: ${r.description}`,
  )
  const aiLines = [
    ...report.aiRecommendedRequirements.map(
      (r) => `[AI-Recommended · Pending Confirmation] [${r.id}] ${r.title}: ${r.description}`,
    ),
    ...report.aiRecommendedNotes,
  ]
  const missingLines = [
    ...report.missingDecisions.clarifications.map(
      (q) =>
        `[${q.priority}] [${q.id}] ${q.question}${q.answered && q.answer ? ` — Answer: ${q.answer}` : ' (Pending)'}`,
    ),
    ...report.missingDecisions.assumptions,
  ]
  const riskLines = [
    ...report.risksDependenciesAndConstraints.conflicts.map(
      (r) => `[Conflict] [${r.id}] ${r.title}: ${r.description}`,
    ),
    ...report.risksDependenciesAndConstraints.constraints,
    ...report.risksDependenciesAndConstraints.excludedDocumentWarnings.map(
      (d) => `Document ${d.filename}: ${d.error_message || d.extraction_status}`,
    ),
  ]
  const deliverableLines = report.deliverablesAndAcceptanceCriteria.map(
    (d) => `[${d.id}] ${d.title} (${d.category ?? 'General'}): ${d.description}`,
  )
  const evidenceLines = report.sourceEvidenceReferences.map(
    (e) =>
      `[${e.reqId}] ${e.title} — ${e.originLabel}${e.sourcePage && !e.originLabel.includes(`p. ${e.sourcePage}`) ? ` (p. ${e.sourcePage})` : ''}: "${e.quote}"`,
  )

  return [
    `# ${brief.title}`,
    '',
    '## 1. Project Overview',
    report.projectOverview.summary,
    '',
    ...(report.projectOverview.objectives.length > 0
      ? report.projectOverview.objectives.map((o) => `- Objective: ${o}`)
      : ['- Objective: None specified']),
    '',
    renderSection('2. Project Type and Platform', [
      `Project Type: ${report.projectTypeAndPlatform.projectType}`,
      `Target Platforms: ${report.projectTypeAndPlatform.platforms.join(', ')}`,
      ...(report.projectTypeAndPlatform.evaluatedCategories.length > 0
        ? [`Evaluated Categories: ${report.projectTypeAndPlatform.evaluatedCategories.join(', ')}`]
        : []),
    ]),
    renderSection('3. User-Provided Requirements', userLines),
    renderSection('4. Document-Extracted Requirements', docLines),
    renderSection('5. Consolidated Functional Requirements & In-Scope Work', [
      ...report.consolidatedFunctionalRequirements,
      ...brief.scope_out.map((item) => `Out of Scope: ${item}`),
    ]),
    renderSection('6. Non-Functional Requirements', report.nonFunctionalRequirements),
    renderSection('7. AI-Recommended Requirements (Optional · Pending Confirmation)', aiLines),
    renderSection('8. User Roles and Workflows', report.userRolesAndWorkflows),
    renderSection('9. Technical Considerations', report.technicalConsiderations),
    renderSection('10. Missing Decisions and Clarifications', missingLines),
    renderSection('11. Risks, Dependencies and Constraints', riskLines),
    renderSection('12. Deliverables and Acceptance Criteria', deliverableLines),
    renderSection('13. Source Evidence and Page References', evidenceLines),
  ].join('\n')
}
