import { BriefReadyApiError } from '../services/apiClient.ts'
import type {
  BriefSectionKey,
  BriefSourceType,
  BriefVersionDetail,
  BriefVersionSummary,
  PersistedBrief,
  SnapshotRecord,
} from '../types/briefready.ts'

export const BRIEF_SOURCE_LABELS: Record<BriefSourceType, string> = {
  AI_GENERATED: 'AI Generated',
  USER_EDITED: 'User Edited',
  CLARIFICATION_SYNC: 'Clarification Sync',
  RESTORED: 'Restored',
}

export const BRIEF_SECTION_LABELS: Record<BriefSectionKey, string> = {
  objectives: 'Objectives',
  scope_in: 'In Scope',
  scope_out: 'Out of Scope',
  target_users: 'Target Users',
  constraints: 'Constraints',
  assumptions: 'Assumptions',
}

export const BRIEF_SECTION_ORDER: readonly BriefSectionKey[] = [
  'objectives',
  'scope_in',
  'scope_out',
  'target_users',
  'constraints',
  'assumptions',
]

/** Formats a backend `BriefSourceType` enum into a human-readable label. */
export function formatBriefSourceLabel(sourceType: BriefSourceType | string): string {
  if (sourceType in BRIEF_SOURCE_LABELS) {
    return BRIEF_SOURCE_LABELS[sourceType as BriefSourceType]
  }
  return sourceType
    .toLowerCase()
    .split('_')
    .map((part) => (part ? part[0].toUpperCase() + part.slice(1) : ''))
    .join(' ')
}

/** Formats an ISO timestamp for version history cards and headers. */
export function formatVersionTimestamp(isoTimestamp: string): string {
  const date = new Date(isoTimestamp)
  if (Number.isNaN(date.getTime())) {
    return isoTimestamp
  }
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date)
}

/** Maps a version detail snapshot into the `PersistedBrief` workspace shape. */
export function mapVersionDetailToPersistedBrief(detail: BriefVersionDetail): PersistedBrief {
  return {
    id: detail.project_brief_id,
    version: detail.version,
    is_current: detail.is_current,
    source_type: detail.change_source,
    revision_note: detail.change_reason,
    restored_from_version: detail.restored_from_version,
    analysis_run_id: detail.analysis_run_id,
    brief: detail.brief,
    created_at: detail.created_at,
    updated_at: detail.created_at,
  }
}

/** Picks default `(fromVersion, toVersion)` comparison pair from newest-first versions. */
export function pickDefaultCompareVersions(
  versions: readonly Pick<BriefVersionSummary, 'version'>[],
): { fromVersion: number; toVersion: number } | null {
  if (versions.length < 2) {
    return null
  }
  const latest = versions[0]
  const previous = versions[1]
  if (previous.version <= latest.version) {
    return { fromVersion: previous.version, toVersion: latest.version }
  }
  return { fromVersion: latest.version, toVersion: previous.version }
}

/** Detects whether a target version is current or shares the current version's content hash. */
export function matchesCurrentBriefContent(
  target: Pick<BriefVersionSummary, 'version' | 'is_current' | 'content_hash'>,
  versions: readonly Pick<BriefVersionSummary, 'version' | 'is_current' | 'content_hash'>[],
  currentVersionNumber: number | null,
): boolean {
  if (target.is_current) {
    return true
  }
  if (currentVersionNumber !== null && target.version === currentVersionNumber) {
    return true
  }
  const currentSummary = versions.find(
    (item) =>
      item.is_current || (currentVersionNumber !== null && item.version === currentVersionNumber),
  )
  if (currentSummary && currentSummary.content_hash && target.content_hash) {
    return currentSummary.content_hash === target.content_hash
  }
  return false
}

export interface RestoreOutcome {
  createdNewVersion: boolean
  message: string
}

/** Summarizes whether restore created a new version or matched the current brief idempotently. */
export function getRestoreOutcomeMessage(
  restored: Pick<BriefVersionDetail, 'version' | 'restored_from_version'>,
  previousCurrentVersion: number | null,
): RestoreOutcome {
  if (previousCurrentVersion !== null && restored.version === previousCurrentVersion) {
    return {
      createdNewVersion: false,
      message: `Target already matches current brief v${restored.version}. No duplicate version was created.`,
    }
  }
  const sourceNote =
    restored.restored_from_version != null
      ? ` from v${restored.restored_from_version}`
      : ''
  return {
    createdNewVersion: true,
    message: `Restored brief${sourceNote} as new version v${restored.version}.`,
  }
}

/** Extracts a concise readable label from a snapshot record (requirement/clarification/deliverable). */
export function getSnapshotRecordLabel(record: SnapshotRecord, fallback: string): string {
  const candidateKeys = ['title', 'text', 'question', 'name', 'description', 'summary']
  for (const key of candidateKeys) {
    const value = record[key]
    if (typeof value === 'string' && value.trim().length > 0) {
      return value.trim()
    }
  }
  return fallback
}

/** Extracts secondary metadata badges from a snapshot record for display in UI lists. */
export function getSnapshotRecordBadges(record: SnapshotRecord): string[] {
  const badges: string[] = []
  const priority = record.priority
  const classification = record.classification
  const status = record.status
  const completed = record.completed
  const answered = record.answered
  const category = record.category

  if (typeof classification === 'string' && classification) {
    badges.push(classification)
  }
  if (typeof priority === 'string' && priority) {
    badges.push(priority)
  }
  if (typeof category === 'string' && category) {
    badges.push(category)
  }
  if (typeof status === 'string' && status) {
    badges.push(status)
  }
  if (typeof completed === 'boolean') {
    badges.push(completed ? 'Completed' : 'Pending')
  }
  if (typeof answered === 'boolean') {
    badges.push(answered ? 'Answered' : 'Open')
  }
  return badges
}

/** Produces clear error messages for version history API failures (401, 404, 422, network). */
export function formatBriefVersionError(err: unknown, fallback: string): string {
  if (err instanceof BriefReadyApiError) {
    if (err.status === 401 || err.status === 403) {
      return 'Your session expired or lacks permission to view version history for this project.'
    }
    if (err.status === 404) {
      return err.message || 'The requested brief version was not found.'
    }
    if (err.status === 422) {
      return err.message || 'The version request parameters are invalid.'
    }
    if (err.status === 0) {
      return 'Network error while contacting BriefReady. Check your connection and try again.'
    }
    return err.message || fallback
  }
  if (err instanceof Error && err.message) {
    return err.message
  }
  return fallback
}
