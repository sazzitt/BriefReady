/** TypeScript domain contracts synchronized with backend FastAPI DTOs. */

export type RequirementStatus = 'CONFIRMED' | 'UNCLEAR' | 'MISSING'

export type ClarificationPriority = 'HIGH' | 'MEDIUM' | 'LOW'

export type ProjectStatus =
  | 'DRAFT'
  | 'ANALYZED'
  | 'IN_CLARIFICATION'
  | 'BRIEF_READY'
  | 'ARCHIVED'

export type ApprovalStatus =
  | 'NONE'
  | 'PENDING_REVIEW'
  | 'APPROVED'
  | 'CHANGES_REQUESTED'

export type ReviewDecision = 'APPROVED' | 'CHANGES_REQUESTED'

export type ShareLinkStatus = 'ACTIVE' | 'EXPIRED' | 'REVOKED'

export type CommentAuthorRole = 'CLIENT' | 'OWNER'

export type ClientClarificationStatus = 'OPEN' | 'ANSWERED' | 'RESOLVED'

export type BriefSourceType =
  | 'AI_GENERATED'
  | 'USER_EDITED'
  | 'CLARIFICATION_SYNC'
  | 'RESTORED'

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

export type RequirementPriority = 'HIGH' | 'MEDIUM' | 'LOW'

export type RequirementSourceType = 'USER_INPUT' | 'DOCUMENT' | 'AI_INFERRED'

export interface RequirementItem {
  id: string
  title: string
  description: string
  status: RequirementStatus
  source_text: string | null
  clarification_needed: boolean
  source_document_id?: string | null
  source_page?: number | null
  source_label?: string | null
  is_inferred?: boolean
  category?: string | null
  priority?: RequirementPriority | null
  source_type?: RequirementSourceType | null
}

export type DocumentFormat = 'PDF' | 'DOCX'

export type DocumentExtractionStatus =
  | 'PENDING'
  | 'PROCESSING'
  | 'COMPLETED'
  | 'FAILED'
  | 'OCR_REQUIRED'
  | 'UNSUPPORTED'

export interface DocumentSummary {
  id: string
  project_id: string
  analysis_run_id: string | null
  filename: string
  mime_type: string
  file_format: DocumentFormat
  file_size_bytes: number
  page_count: number | null
  extracted_char_count: number
  extraction_status: DocumentExtractionStatus
  error_code: string | null
  error_message: string | null
  processed_at: string | null
  created_at: string
  updated_at: string
  deduplicated: boolean
}

export interface DocumentListResponse {
  project_id: string
  documents: DocumentSummary[]
  total: number
}

export interface DocumentPageSegment {
  page: number
  label: string
  text: string
  char_count: number
}

export interface DocumentContentResponse {
  document: DocumentSummary
  extracted_text: string | null
  page_segments: DocumentPageSegment[]
  attributed_requirements: RequirementItem[]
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
  approval_status?: ApprovalStatus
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
  revision_note?: string | null
  restored_from_version?: number | null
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
  documents?: DocumentSummary[]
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
  revision_note?: string | null
}

export interface BriefRestoreRequest {
  revision_note?: string | null
}

export interface BriefVersionSummary {
  id: string
  project_id: string
  project_brief_id: string
  version: number
  is_current: boolean
  change_source: BriefSourceType
  change_reason: string | null
  restored_from_version: number | null
  content_hash: string
  title: string
  analysis_run_id: string | null
  created_at: string
}

export type SnapshotRecord = Record<string, unknown>

export interface BriefVersionDetail extends BriefVersionSummary {
  brief: ProjectBrief
  requirements_snapshot: SnapshotRecord[]
  clarifications_snapshot: SnapshotRecord[]
  deliverables_snapshot: SnapshotRecord[]
}

export interface BriefVersionListResponse {
  project_id: string
  current_version: number | null
  versions: BriefVersionSummary[]
  total: number
  limit: number
  offset: number
}

export interface ScalarFieldDiff {
  changed: boolean
  before: string
  after: string
}

export interface ModifiedTextItem {
  before: string
  after: string
}

export interface ListSectionDiff {
  added: string[]
  removed: string[]
  modified: ModifiedTextItem[]
  unchanged_count: number
}

export type BriefSectionKey =
  | 'objectives'
  | 'scope_in'
  | 'scope_out'
  | 'target_users'
  | 'constraints'
  | 'assumptions'

export interface EntityModifiedItem {
  key: string
  changed_fields: string[]
  before: SnapshotRecord
  after: SnapshotRecord
}

export interface StructuredEntityDiff {
  added: SnapshotRecord[]
  removed: SnapshotRecord[]
  modified: EntityModifiedItem[]
  unchanged_count: number
}

export interface DiffSummaryCounts {
  added_count: number
  removed_count: number
  modified_count: number
}

export interface BriefVersionComparison {
  project_id: string
  from_version: BriefVersionSummary
  to_version: BriefVersionSummary
  has_changes: boolean
  changed_sections: string[]
  summary_counts: DiffSummaryCounts
  scalar_changes: {
    title: ScalarFieldDiff
    summary: ScalarFieldDiff
  }
  section_changes: Record<BriefSectionKey, ListSectionDiff>
  requirements_diff: StructuredEntityDiff
  clarifications_diff: StructuredEntityDiff
  deliverables_diff: StructuredEntityDiff
}

export interface DeliverableToggleRequest {
  completed: boolean
}

export interface ShareLinkCreateRequest {
  label?: string | null
  allow_clarifications?: boolean
  expires_in_days?: number
  reset_approval_status?: boolean
}

export interface ShareLinkSummary {
  id: string
  project_id: string
  label: string | null
  allow_clarifications: boolean
  is_active: boolean
  status: ShareLinkStatus
  expires_at: string
  revoked_at: string | null
  created_at: string
  updated_at: string
}

export interface ShareLinkCreateResponse {
  share_link: ShareLinkSummary
  share_token: string
  approval_status: ApprovalStatus
}

export interface ShareLinkListResponse {
  items: ShareLinkSummary[]
  total: number
}

export interface OwnerBriefReviewItem {
  id: string
  project_id: string
  project_brief_id: string
  share_link_id: string | null
  brief_version: number
  decision: ReviewDecision
  reviewer_name: string
  reviewer_email: string | null
  feedback: string | null
  created_at: string
}

export interface OwnerReviewListResponse {
  approval_status: ApprovalStatus
  items: OwnerBriefReviewItem[]
  total: number
  limit: number
  offset: number
  has_more: boolean
}

export interface SharedBrief {
  id: string
  version: number
  source_type: BriefSourceType
  title: string
  summary: string
  objectives: string[]
  scope_in: string[]
  scope_out: string[]
  target_users: string[]
  constraints: string[]
  assumptions: string[]
  revision_note: string | null
  restored_from_version: number | null
  created_at: string
  updated_at: string
}

export interface SharedClarificationItem {
  id: string
  question_code: string
  question: string
  priority: ClarificationPriority
  reason: string
  answered: boolean
  answer: string | null
  answered_at: string | null
  display_order: number
}

export interface SharedClarificationListResponse {
  allow_clarifications: boolean
  items: SharedClarificationItem[]
}

export interface SharedClarificationAnswerRequest {
  answered: boolean
  answer: string
}

export interface SharedReviewItem {
  id: string
  project_brief_id: string
  brief_version: number
  decision: ReviewDecision
  reviewer_name: string
  feedback: string | null
  created_at: string
}

export interface SharedReviewWorkspace {
  project_title: string
  approval_status: ApprovalStatus
  allow_clarifications: boolean
  expires_at: string
  brief: SharedBrief | null
  clarifications: SharedClarificationItem[]
  reviews: SharedReviewItem[]
  comments?: SharedCommentItem[]
  clarification_requests?: SharedClarificationRequestItem[]
}

export interface OwnerCommentCreateRequest {
  share_link_id?: string | null
  parent_comment_id?: string | null
  author_name?: string | null
  body: string
}

export interface OwnerCommentItem {
  id: string
  project_id: string
  share_link_id: string
  share_link_label: string | null
  parent_comment_id: string | null
  author_role: CommentAuthorRole
  author_name: string
  body: string
  owner_read_at: string | null
  created_at: string
}

export interface OwnerCommentListResponse {
  items: OwnerCommentItem[]
  total: number
  unread_client_count: number
}

export interface OwnerCommentMarkReadRequest {
  share_link_id?: string | null
}

export interface OwnerCommentMarkReadResponse {
  marked_count: number
  unread_client_count: number
}

export interface SharedCommentCreateRequest {
  author_name: string
  body: string
  parent_comment_id?: string | null
}

export interface SharedCommentItem {
  id: string
  parent_comment_id: string | null
  author_role: CommentAuthorRole
  author_name: string
  body: string
  created_at: string
}

export interface SharedCommentListResponse {
  items: SharedCommentItem[]
  total: number
}

export interface OwnerClarificationRequestItem {
  id: string
  project_id: string
  share_link_id: string
  share_link_label: string | null
  requester_name: string
  question: string
  context_note: string | null
  status: ClientClarificationStatus
  owner_response: string | null
  responded_at: string | null
  resolved_at: string | null
  created_at: string
  updated_at: string
}

export interface OwnerClarificationRequestListResponse {
  items: OwnerClarificationRequestItem[]
  total: number
  open_count: number
  answered_count: number
  resolved_count: number
}

export interface OwnerClarificationRequestUpdateRequest {
  status?: ClientClarificationStatus | null
  owner_response?: string | null
}

export interface SharedClarificationRequestCreateRequest {
  requester_name: string
  question: string
  context_note?: string | null
}

export interface SharedClarificationRequestItem {
  id: string
  requester_name: string
  question: string
  context_note: string | null
  status: ClientClarificationStatus
  owner_response: string | null
  responded_at: string | null
  resolved_at: string | null
  created_at: string
  updated_at: string
}

export interface SharedClarificationRequestListResponse {
  allow_clarifications: boolean
  items: SharedClarificationRequestItem[]
}

export interface SharedReviewApprovalRequest {
  reviewer_name: string
  reviewer_email?: string | null
  feedback?: string | null
}

export interface SharedReviewChangesRequest {
  reviewer_name: string
  reviewer_email?: string | null
  feedback: string
}

export interface SharedReviewSubmissionResponse {
  approval_status: ApprovalStatus
  review: SharedReviewItem
}

export interface JudgeDemoLoginResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number | null
  user_id: string
  email: string
  full_name: string | null
  is_demo: boolean
}

export interface JudgeSampleProjectResponse {
  workspace: ProjectWorkspace
  reused_project: boolean
  reused_document: boolean
  sample_pdf_filename: string
}

export type GenerationJobStatus = 'RUNNING' | 'COMPLETED' | 'FAILED'

export type GenerationJobStage =
  | 'queued'
  | 'analyzing_requirements'
  | 'identifying_artifacts'
  | 'generating_brief'
  | 'preparing_results'
  | 'completed'
  | 'failed'

export interface GenerationJobStatusResponse {
  job_id: string
  project_id: string
  status: GenerationJobStatus
  stage: GenerationJobStage
  started_at: string
  updated_at: string
  workspace: ProjectWorkspace | null
  error_code: string | null
  error_message: string | null
}
