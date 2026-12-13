import type { AnalysisProgressState } from './analysis-progress.ts'
import {
  applyDocumentUploadProgress,
  beginPipelineAnalysisStage,
  completeAnalysisProgress,
  createRunningAnalysisProgress,
  failAnalysisProgress,
  formatAnalysisFailureMessage,
} from './analysis-progress.ts'
import type {
  ClientRequest,
  DocumentSummary,
  ProjectCreateResponse,
  ProjectGenerateResponse,
  ProjectSummary,
  ProjectWorkspace,
} from '../types/briefready.ts'
import type { WorkspaceSectionId } from './workspace-helpers.ts'

export interface GenerationApiAdapter {
  createAndGenerateProject: (
    payload: ClientRequest,
    signal?: AbortSignal,
  ) => Promise<ProjectGenerateResponse>
  createProject: (
    payload: { original_text: string; project_context?: string | null },
    signal?: AbortSignal,
  ) => Promise<ProjectCreateResponse>
  uploadProjectDocument: (
    projectId: string,
    file: File,
    options?: {
      filename?: string
      claimTokenOverride?: string
      signal?: AbortSignal
      onUploadProgress?: (percent: number) => void
    },
  ) => Promise<DocumentSummary>
  generateForProject: (
    projectId: string,
    payload?: ClientRequest,
    signal?: AbortSignal,
  ) => Promise<ProjectWorkspace>
}

export interface AnalysisWorkflowCallbacks {
  isCurrentAttempt: () => boolean
  startPipelineTimer: () => void
  stopPipelineTimer: () => void
  onStartGeneration: (initialProgress: AnalysisProgressState) => void
  onUpdateProgress: (updater: (prev: AnalysisProgressState) => AnalysisProgressState) => void
  onPersistClaimToken: (claimToken: string) => void
  onApplyCompletedWorkspace: (options: {
    workspace: ProjectWorkspace
    infoMessage: string
    warningMessage: string | null
    nextSection: WorkspaceSectionId
  }) => void
  onApplyPartialDraft: (options: {
    project: ProjectSummary
    documents: DocumentSummary[]
    errorMessage: string
  }) => void
  onFailGeneration: (errorMessage: string) => void
  onFinishGeneration: () => void
  formatUploadError: (err: unknown, fallback: string) => string
}

function isAbortLikeError(err: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) {
    return true
  }
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  )
}

function makeUploadDetail(
  index: number,
  totalFiles: number,
  filename: string,
  bytePercent: number,
): {
  currentIndex: number
  totalFiles: number
  filename: string
  bytePercent: number
} {
  return {
    currentIndex: index,
    totalFiles,
    filename,
    bytePercent,
  }
}

/**
 * Runs create/upload/generate or existing-project regeneration with strict
 * attempt-token cancellation guards so HTTP 201 completion always stops timers,
 * resets loading state, hydrates workspace, and navigates cleanly.
 */
export async function executeNewProjectGeneration(options: {
  api: GenerationApiAdapter
  payload: ClientRequest
  stagedFiles?: File[]
  signal?: AbortSignal
  callbacks: AnalysisWorkflowCallbacks
}): Promise<boolean> {
  const { api, payload, stagedFiles = [], signal, callbacks } = options
  const hasFiles = stagedFiles.length > 0

  callbacks.onStartGeneration(
    createRunningAnalysisProgress({
      includeDocumentUploadStages: hasFiles,
      firstFilename: stagedFiles[0]?.name,
      totalFiles: stagedFiles.length,
    }),
  )

  let createdProject: ProjectSummary | null = null
  const uploadedDocs: DocumentSummary[] = []
  const uploadWarnings: string[] = []

  try {
    if (!hasFiles) {
      callbacks.startPipelineTimer()
      const response = await api.createAndGenerateProject(payload, signal)
      if (!callbacks.isCurrentAttempt()) {
        return false
      }
      callbacks.stopPipelineTimer()
      if (!response || !response.workspace || !response.workspace.project) {
        throw new Error('Generation completed without a valid workspace payload.')
      }
      if (response.claim_token) {
        callbacks.onPersistClaimToken(response.claim_token)
      }
      callbacks.onUpdateProgress((prev) => completeAnalysisProgress(prev))
      callbacks.onApplyCompletedWorkspace({
        workspace: response.workspace,
        infoMessage: 'Analysis, project brief, and deliverables generated.',
        warningMessage: null,
        nextSection: 'results-dashboard',
      })
      return true
    }

    const created = await api.createProject(
      {
        original_text: payload.original_text,
        project_context: payload.project_context,
      },
      signal,
    )
    if (!callbacks.isCurrentAttempt()) {
      return false
    }
    createdProject = created.project
    if (created.claim_token) {
      callbacks.onPersistClaimToken(created.claim_token)
    }

    for (let idx = 0; idx < stagedFiles.length; idx += 1) {
      if (!callbacks.isCurrentAttempt()) {
        return false
      }
      const file = stagedFiles[idx]
      callbacks.onUpdateProgress((prev) =>
        applyDocumentUploadProgress(
          prev,
          makeUploadDetail(idx + 1, stagedFiles.length, file.name, 0),
        ),
      )
      try {
        const doc = await api.uploadProjectDocument(created.project.id, file, {
          filename: file.name,
          claimTokenOverride: created.claim_token ?? undefined,
          signal,
          onUploadProgress: (percent) => {
            if (!callbacks.isCurrentAttempt()) {
              return
            }
            callbacks.onUpdateProgress((prev) =>
              applyDocumentUploadProgress(
                prev,
                makeUploadDetail(idx + 1, stagedFiles.length, file.name, percent),
              ),
            )
          },
        })
        if (!callbacks.isCurrentAttempt()) {
          return false
        }
        uploadedDocs.push(doc)
        if (doc.extraction_status !== 'COMPLETED') {
          uploadWarnings.push(
            `${doc.filename}: ${doc.error_message || doc.extraction_status}`,
          )
        }
      } catch (err) {
        if (isAbortLikeError(err, signal) || !callbacks.isCurrentAttempt()) {
          return false
        }
        uploadWarnings.push(
          callbacks.formatUploadError(err, `Failed to upload "${file.name}".`),
        )
      }
    }

    callbacks.onUpdateProgress((prev) => beginPipelineAnalysisStage(prev))
    callbacks.startPipelineTimer()
    const generatedWorkspace = await api.generateForProject(
      created.project.id,
      payload,
      signal,
    )
    if (!callbacks.isCurrentAttempt()) {
      return false
    }
    callbacks.stopPipelineTimer()
    if (!generatedWorkspace || !generatedWorkspace.project) {
      throw new Error('Generation completed without a valid workspace payload.')
    }

    const readyCount = (generatedWorkspace.documents ?? uploadedDocs).filter(
      (doc) => doc.extraction_status === 'COMPLETED',
    ).length
    callbacks.onUpdateProgress((prev) => completeAnalysisProgress(prev))
    callbacks.onApplyCompletedWorkspace({
      workspace: generatedWorkspace,
      infoMessage:
        readyCount > 0
          ? `Analysis, project brief, and deliverables generated using ${readyCount} extracted document(s).`
          : 'Analysis, project brief, and deliverables generated.',
      warningMessage: uploadWarnings.length > 0 ? uploadWarnings[0] : null,
      nextSection: 'results-dashboard',
    })
    return true
  } catch (err) {
    if (isAbortLikeError(err, signal) || !callbacks.isCurrentAttempt()) {
      return false
    }
    callbacks.stopPipelineTimer()
    const safeErr = formatAnalysisFailureMessage(
      err,
      'Failed to generate project workspace.',
    )
    if (createdProject) {
      const partialMsg =
        uploadedDocs.length > 0
          ? `Documents saved to project, but AI generation did not complete: ${safeErr}`
          : safeErr
      callbacks.onUpdateProgress((prev) => failAnalysisProgress(prev, partialMsg))
      callbacks.onApplyPartialDraft({
        project: createdProject,
        documents: uploadedDocs,
        errorMessage: partialMsg,
      })
      return true
    }
    callbacks.onUpdateProgress((prev) => failAnalysisProgress(prev, safeErr))
    callbacks.onFailGeneration(safeErr)
    return false
  } finally {
    if (callbacks.isCurrentAttempt()) {
      callbacks.stopPipelineTimer()
      callbacks.onFinishGeneration()
    }
  }
}

/** Re-runs AI generation on an existing project using identical completion guards. */
export async function executeExistingProjectRegeneration(options: {
  api: Pick<GenerationApiAdapter, 'generateForProject'>
  projectId: string
  payload?: ClientRequest
  signal?: AbortSignal
  callbacks: Pick<
    AnalysisWorkflowCallbacks,
    | 'isCurrentAttempt'
    | 'startPipelineTimer'
    | 'stopPipelineTimer'
    | 'onStartGeneration'
    | 'onUpdateProgress'
    | 'onApplyCompletedWorkspace'
    | 'onFailGeneration'
    | 'onFinishGeneration'
  >
}): Promise<boolean> {
  const { api, projectId, payload, signal, callbacks } = options
  callbacks.onStartGeneration(
    createRunningAnalysisProgress({
      includeDocumentUploadStages: false,
    }),
  )
  callbacks.startPipelineTimer()
  try {
    const updated = await api.generateForProject(projectId, payload, signal)
    if (!callbacks.isCurrentAttempt()) {
      return false
    }
    callbacks.stopPipelineTimer()
    if (!updated || !updated.project) {
      throw new Error('Generation completed without a valid workspace payload.')
    }
    const analyzedDocsCount = (updated.documents ?? []).filter(
      (doc) =>
        doc.extraction_status === 'COMPLETED' &&
        doc.analysis_run_id === updated.current_analysis_run?.id,
    ).length
    callbacks.onUpdateProgress((prev) => completeAnalysisProgress(prev))
    callbacks.onApplyCompletedWorkspace({
      workspace: updated,
      infoMessage:
        analyzedDocsCount > 0
          ? `Project workspace updated with analysis run v${updated.current_analysis_run?.version ?? 1} incorporating ${analyzedDocsCount} document(s).`
          : 'Project workspace updated with a new analysis snapshot.',
      warningMessage: null,
      nextSection: 'results-dashboard',
    })
    return true
  } catch (err) {
    if (isAbortLikeError(err, signal) || !callbacks.isCurrentAttempt()) {
      return false
    }
    callbacks.stopPipelineTimer()
    const safeErr = formatAnalysisFailureMessage(err, 'Failed to re-analyze project.')
    callbacks.onUpdateProgress((prev) => failAnalysisProgress(prev, safeErr))
    callbacks.onFailGeneration(safeErr)
    return false
  } finally {
    if (callbacks.isCurrentAttempt()) {
      callbacks.stopPipelineTimer()
      callbacks.onFinishGeneration()
    }
  }
}
