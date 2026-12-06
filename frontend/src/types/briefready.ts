/** TypeScript domain contracts synchronized with backend FastAPI DTOs. */

export type RequirementStatus = 'CONFIRMED' | 'UNCLEAR' | 'MISSING'

export type ClarificationPriority = 'HIGH' | 'MEDIUM' | 'LOW'

export type ProjectStatus =
  | 'DRAFT'
  | 'ANALYZED'
  | 'IN_CLARIFICATION'
  | 'BRIEF_READY'
  | 'ARCHIVED'

export type BriefSourceType = 'AI_GENERATED' | 'USER_EDITED'

export interface HealthResponse {
  status: string
  service: string
  version: string
  environment: string
}

export interface ClientRequest {
  original_text: string
  project_context?: string | null
}

export interface RequirementItem {
  id: string
  title: string
  description: string
  status: RequirementStatus
  source_text: string | null
  clarification_needed: boolean
}

export interface AnalysisResponse {
  original_request: string
  requirements: RequirementItem[]
  total_requirements: number
  confirmed_count: number
  unclear_count: number
  missing_count: number
}

export interface ClarificationQuestion {
  id: string
  question: string
  priority: ClarificationPriority
  reason: string
  related_requirement_ids: string[]
  answered: boolean
  answer: string | null
}

export interface ProjectBrief {
  title: string
  summary: string
  objectives: string[]
  scope_in: string[]
  scope_out: string[]
  target_users: string[]
  constraints: string[]
  assumptions: string[]
}

export interface DeliverableItem {
  id: string
  title: string
  description: string
  category: string | null
  completed: boolean
  related_requirement_ids: string[]
}

export interface BriefReadyPipelineResponse {
  analysis: AnalysisResponse
  clarifications: ClarificationQuestion[]
  brief: ProjectBrief
  deliverables: DeliverableItem[]
}

export interface ProjectCreateRequest {
  title?: string | null
  original_text: string
  project_context?: string | null
}

export interface ProjectUpdateRequest {
  title?: string | null
  original_text?: string | null
  project_context?: string | null
  status?: ProjectStatus | null
}

export interface ProjectSummary {
  id: string
  title: string
  original_text: string
  project_context: string | null
  status: ProjectStatus
  is_anonymous: boolean
  claim_expires_at: string | null
  created_at: string
  updated_at: string
}

export interface ProjectCreateResponse {
  project: ProjectSummary
  claim_token: string | null
}

export interface ProjectListResponse {
  projects: ProjectSummary[]
  total: number
}

export interface PersistedAnalysisRun {
  id: string
  version: number
  model_name: string
  is_current: boolean
  analysis: AnalysisResponse
  created_at: string
  updated_at: string
}

export interface PersistedClarificationItem extends ClarificationQuestion {
  db_id: string
  answered_at: string | null
}

export interface PersistedBrief {
  id: string
  version: number
  is_current: boolean
  source_type: BriefSourceType
  analysis_run_id: string | null
  brief: ProjectBrief
  created_at: string
  updated_at: string
}

export interface PersistedDeliverableItem extends DeliverableItem {
  db_id: string
  completed_at: string | null
}

export interface ProjectWorkspace {
  project: ProjectSummary
  current_analysis_run: PersistedAnalysisRun | null
  clarifications: PersistedClarificationItem[]
  current_brief: PersistedBrief | null
  deliverables: PersistedDeliverableItem[]
}

export interface ProjectGenerateResponse {
  workspace: ProjectWorkspace
  claim_token: string | null
}

export interface ProjectClaimResponse {
  project: ProjectSummary
}

export interface ClarificationAnswerRequest {
  answered: boolean
  answer?: string | null
}

export interface BriefUpdateRequest {
  brief: ProjectBrief
}

export interface DeliverableToggleRequest {
  completed: boolean
}
