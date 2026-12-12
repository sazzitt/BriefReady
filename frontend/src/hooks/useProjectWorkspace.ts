import { useCallback, useEffect, useMemo, useState } from 'react'
import { useAuth } from '@/hooks/useAuth'
import { useBriefReadyApi } from '@/hooks/useBriefReadyApi'
import {
  clearStoredClaimToken,
  getStoredClaimToken,
  setStoredClaimToken,
} from '@/lib/claim-token'
import {
  applyUpdatedBrief,
  applyUpdatedClarification,
  applyUpdatedDeliverable,
  applyUpdatedDocuments,
  computeWorkspaceMetrics,
  upsertProjectSummary,
  type WorkspaceSectionId,
} from '@/lib/workspace-helpers'
import { formatDocumentApiError } from '@/lib/document-helpers'
import {
  formatBriefVersionError,
  getRestoreOutcomeMessage,
  mapVersionDetailToPersistedBrief,
} from '@/lib/brief-version-helpers'
import { BriefReadyApiError } from '@/services'
import type {
  ApprovalStatus,
  BriefVersionDetail,
  ClientRequest,
  DocumentSummary,
  ProjectBrief,
  ProjectSummary,
  ProjectWorkspace,
} from '@/types'

function formatErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof BriefReadyApiError) {
    return err.message || fallback
  }
  if (err instanceof Error && err.message) {
    return err.message
  }
  return fallback
}

export function useProjectWorkspace() {
  const api = useBriefReadyApi()
  const { status: authStatus } = useAuth()

  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [activeWorkspace, setActiveWorkspace] = useState<ProjectWorkspace | null>(null)
  const [activeSection, setActiveSection] = useState<WorkspaceSectionId>('request-input')

  const [isLoadingWorkspace, setIsLoadingWorkspace] = useState(false)
  const [isGenerating, setIsGenerating] = useState(false)
  const [isSavingBrief, setIsSavingBrief] = useState(false)
  const [isRegeneratingBrief, setIsRegeneratingBrief] = useState(false)
  const [isClaiming, setIsClaiming] = useState(false)
  const [mutatingIds, setMutatingIds] = useState<Set<string>>(() => new Set())

  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)
  const [hasStoredAnonToken, setHasStoredAnonToken] = useState<boolean>(() =>
    Boolean(getStoredClaimToken()),
  )

  const metrics = useMemo(
    () => computeWorkspaceMetrics(activeWorkspace),
    [activeWorkspace],
  )

  const loadWorkspace = useCallback(
    async (projectId: string, nextSection?: WorkspaceSectionId) => {
      setIsLoadingWorkspace(true)
      setErrorMessage(null)
      try {
        const workspace = await api.getProjectWorkspace(projectId)
        setActiveWorkspace(workspace)
        setProjects((prev) => upsertProjectSummary(prev, workspace.project))
        if (nextSection) {
          setActiveSection(nextSection)
        }
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to load project workspace.'))
      } finally {
        setIsLoadingWorkspace(false)
      }
    },
    [api],
  )

  useEffect(() => {
    if (authStatus === 'loading') {
      return
    }
    const canFetch = authStatus === 'authenticated' || Boolean(getStoredClaimToken())
    if (!canFetch) {
      return
    }
    let cancelled = false
    api
      .listProjects()
      .then((response) => {
        if (!cancelled) {
          setProjects(response.projects)
        }
      })
      .catch((err) => {
        if (!cancelled && !(err instanceof BriefReadyApiError && err.isUnauthorized)) {
          setErrorMessage(formatErrorMessage(err, 'Unable to load saved projects.'))
        }
      })
    return () => {
      cancelled = true
    }
  }, [api, authStatus])

  const startNewProject = useCallback(() => {
    setActiveWorkspace(null)
    setActiveSection('request-input')
    setErrorMessage(null)
    setInfoMessage(null)
  }, [])

  const submitNewRequest = useCallback(
    async (payload: ClientRequest, stagedFiles: File[] = []) => {
      setIsGenerating(true)
      setErrorMessage(null)
      setInfoMessage(null)
      try {
        if (stagedFiles.length === 0) {
          const response = await api.createAndGenerateProject(payload)
          if (response.claim_token) {
            setStoredClaimToken(response.claim_token)
            setHasStoredAnonToken(true)
          }
          setActiveWorkspace(response.workspace)
          setProjects((prev) => upsertProjectSummary(prev, response.workspace.project))
          setActiveSection('results-dashboard')
          setInfoMessage('Analysis, project brief, and deliverables generated.')
          return
        }

        const created = await api.createProject({
          original_text: payload.original_text,
          project_context: payload.project_context,
        })
        if (created.claim_token) {
          setStoredClaimToken(created.claim_token)
          setHasStoredAnonToken(true)
        }

        const uploadedDocs: DocumentSummary[] = []
        const uploadWarnings: string[] = []
        for (const file of stagedFiles) {
          try {
            const doc = await api.uploadProjectDocument(created.project.id, file, {
              filename: file.name,
              claimTokenOverride: created.claim_token ?? undefined,
            })
            uploadedDocs.push(doc)
            if (doc.extraction_status !== 'COMPLETED') {
              uploadWarnings.push(
                `${doc.filename}: ${doc.error_message || doc.extraction_status}`,
              )
            }
          } catch (err) {
            uploadWarnings.push(
              formatDocumentApiError(err, `Failed to upload "${file.name}".`),
            )
          }
        }

        const generatedWorkspace = await api.generateForProject(created.project.id, payload)
        setActiveWorkspace(generatedWorkspace)
        setProjects((prev) => upsertProjectSummary(prev, generatedWorkspace.project))
        setActiveSection('results-dashboard')

        const readyCount = (generatedWorkspace.documents ?? uploadedDocs).filter(
          (doc) => doc.extraction_status === 'COMPLETED',
        ).length
        if (uploadWarnings.length > 0) {
          setErrorMessage(uploadWarnings[0])
        }
        setInfoMessage(
          readyCount > 0
            ? `Analysis, project brief, and deliverables generated using ${readyCount} extracted document(s).`
            : 'Analysis, project brief, and deliverables generated.',
        )
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to generate project workspace.'))
      } finally {
        setIsGenerating(false)
      }
    },
    [api],
  )

  const regenerateExistingProject = useCallback(
    async (payload?: ClientRequest) => {
      if (!activeWorkspace) {
        return
      }
      setIsGenerating(true)
      setErrorMessage(null)
      setInfoMessage(null)
      try {
        const updated = await api.generateForProject(activeWorkspace.project.id, payload)
        setActiveWorkspace(updated)
        setProjects((prev) => upsertProjectSummary(prev, updated.project))
        setActiveSection('results-dashboard')
        const analyzedDocsCount = (updated.documents ?? []).filter(
          (doc) =>
            doc.extraction_status === 'COMPLETED' &&
            doc.analysis_run_id === updated.current_analysis_run?.id,
        ).length
        setInfoMessage(
          analyzedDocsCount > 0
            ? `Project workspace updated with analysis run v${updated.current_analysis_run?.version ?? 1} incorporating ${analyzedDocsCount} document(s).`
            : 'Project workspace updated with a new analysis snapshot.',
        )
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to re-analyze project.'))
      } finally {
        setIsGenerating(false)
      }
    },
    [api, activeWorkspace],
  )

  const applyProjectDocuments = useCallback((nextDocuments: DocumentSummary[]) => {
    setActiveWorkspace((prev) => (prev ? applyUpdatedDocuments(prev, nextDocuments) : prev))
  }, [])

  const applyProjectApprovalStatus = useCallback((nextStatus: ApprovalStatus) => {
    setActiveWorkspace((prev) => {
      if (!prev || prev.project.approval_status === nextStatus) {
        return prev
      }
      const nextProject: ProjectSummary = {
        ...prev.project,
        approval_status: nextStatus,
      }
      setProjects((list) => upsertProjectSummary(list, nextProject))
      return {
        ...prev,
        project: nextProject,
      }
    })
  }, [])

  const deleteProjectById = useCallback(
    async (projectId: string) => {
      setErrorMessage(null)
      setInfoMessage(null)
      try {
        await api.deleteProject(projectId)
        setProjects((prev) => prev.filter((item) => item.id !== projectId))
        if (activeWorkspace?.project.id === projectId) {
          setActiveWorkspace(null)
          setActiveSection('request-input')
        }
        setInfoMessage('Project deleted.')
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Unable to delete project.'))
      }
    },
    [api, activeWorkspace],
  )

  const answerClarificationItem = useCallback(
    async (
      clarificationDbId: string,
      payload: { answered: boolean; answer: string | null },
    ) => {
      if (!activeWorkspace) {
        return
      }
      setErrorMessage(null)
      setMutatingIds((prev) => new Set(prev).add(clarificationDbId))
      try {
        const updated = await api.answerClarification(
          activeWorkspace.project.id,
          clarificationDbId,
          payload,
        )
        setActiveWorkspace((prev) =>
          prev ? applyUpdatedClarification(prev, updated) : prev,
        )
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to update clarification answer.'))
      } finally {
        setMutatingIds((prev) => {
          const next = new Set(prev)
          next.delete(clarificationDbId)
          return next
        })
      }
    },
    [api, activeWorkspace],
  )

  const saveBriefEdits = useCallback(
    async (brief: ProjectBrief, revisionNote?: string | null) => {
      if (!activeWorkspace) {
        return
      }
      const previousVersion = activeWorkspace.current_brief?.version ?? null
      setIsSavingBrief(true)
      setErrorMessage(null)
      setInfoMessage(null)
      try {
        const saved = await api.saveEditedBrief(activeWorkspace.project.id, {
          brief,
          revision_note: revisionNote?.trim() ? revisionNote.trim() : null,
        })
        setActiveWorkspace((prev) => (prev ? applyUpdatedBrief(prev, saved) : prev))
        setProjects((prev) =>
          prev.map((item) =>
            item.id === activeWorkspace.project.id
              ? { ...item, title: saved.brief.title }
              : item,
          ),
        )
        if (previousVersion !== null && saved.version === previousVersion) {
          setInfoMessage(`No changes detected — brief remains at v${saved.version}.`)
        } else {
          setInfoMessage(`Saved project brief v${saved.version}.`)
        }
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to save project brief edits.'))
      } finally {
        setIsSavingBrief(false)
      }
    },
    [api, activeWorkspace],
  )

  const applyRestoredBriefVersion = useCallback(
    async (restoredDetail: BriefVersionDetail) => {
      if (!activeWorkspace) {
        return
      }
      const previousVersion = activeWorkspace.current_brief?.version ?? null
      const mappedBrief = mapVersionDetailToPersistedBrief(restoredDetail)
      setActiveWorkspace((prev) => (prev ? applyUpdatedBrief(prev, mappedBrief) : prev))
      setProjects((prev) =>
        prev.map((item) =>
          item.id === activeWorkspace.project.id
            ? { ...item, title: mappedBrief.brief.title }
            : item,
        ),
      )
      const outcome = getRestoreOutcomeMessage(restoredDetail, previousVersion)
      setErrorMessage(null)
      setInfoMessage(outcome.message)

      try {
        const freshWorkspace = await api.getProjectWorkspace(activeWorkspace.project.id)
        setActiveWorkspace(freshWorkspace)
      } catch (err) {
        setErrorMessage(formatBriefVersionError(err, 'Brief restored, but workspace refresh failed.'))
      }
    },
    [api, activeWorkspace],
  )

  const regenerateBriefFromClarifications = useCallback(async () => {
    if (!activeWorkspace) {
      return
    }
    setIsRegeneratingBrief(true)
    setErrorMessage(null)
    setInfoMessage(null)
    try {
      const updatedBrief = await api.regenerateBrief(activeWorkspace.project.id)
      setActiveWorkspace((prev) =>
        prev ? applyUpdatedBrief(prev, updatedBrief) : prev,
      )
      setActiveSection('project-brief')
      setInfoMessage(`Regenerated project brief v${updatedBrief.version} with your answers.`)
    } catch (err) {
      setErrorMessage(formatErrorMessage(err, 'Failed to regenerate project brief.'))
    } finally {
      setIsRegeneratingBrief(false)
    }
  }, [api, activeWorkspace])

  const toggleDeliverableItem = useCallback(
    async (deliverableDbId: string, completed: boolean) => {
      if (!activeWorkspace) {
        return
      }
      setErrorMessage(null)
      setMutatingIds((prev) => new Set(prev).add(deliverableDbId))
      try {
        const updated = await api.toggleDeliverable(
          activeWorkspace.project.id,
          deliverableDbId,
          { completed },
        )
        setActiveWorkspace((prev) =>
          prev ? applyUpdatedDeliverable(prev, updated) : prev,
        )
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to update deliverable status.'))
      } finally {
        setMutatingIds((prev) => {
          const next = new Set(prev)
          next.delete(deliverableDbId)
          return next
        })
      }
    },
    [api, activeWorkspace],
  )

  const claimCurrentAnonymousProject = useCallback(async () => {
    if (!activeWorkspace || !activeWorkspace.project.is_anonymous) {
      return
    }
    const token = getStoredClaimToken()
    if (!token) {
      setErrorMessage('Anonymous claim token was not found in browser storage.')
      return
    }
    setIsClaiming(true)
    setErrorMessage(null)
    setInfoMessage(null)
    try {
      const result = await api.claimProject(activeWorkspace.project.id, token)
      setActiveWorkspace((prev) =>
        prev ? { ...prev, project: result.project } : prev,
      )
      const listed = await api.listProjects()
      setProjects(upsertProjectSummary(listed.projects, result.project))
      const hasRemainingAnonymous = listed.projects.some(
        (item) => item.is_anonymous && item.id !== result.project.id,
      )
      if (!hasRemainingAnonymous) {
        clearStoredClaimToken()
        setHasStoredAnonToken(false)
      }
      setInfoMessage('Project claimed and saved to your account.')
    } catch (err) {
      setErrorMessage(formatErrorMessage(err, 'Failed to claim anonymous project.'))
    } finally {
      setIsClaiming(false)
    }
  }, [api, activeWorkspace])

  const dismissMessages = useCallback(() => {
    setErrorMessage(null)
    setInfoMessage(null)
  }, [])

  return {
    projects,
    activeWorkspace,
    activeSection,
    metrics,
    hasStoredAnonToken,
    isLoadingWorkspace,
    isGenerating,
    isSavingBrief,
    isRegeneratingBrief,
    isClaiming,
    mutatingIds,
    errorMessage,
    infoMessage,
    setActiveSection,
    startNewProject,
    loadWorkspace,
    submitNewRequest,
    regenerateExistingProject,
    deleteProjectById,
    answerClarificationItem,
    saveBriefEdits,
    applyRestoredBriefVersion,
    applyProjectDocuments,
    applyProjectApprovalStatus,
    regenerateBriefFromClarifications,
    toggleDeliverableItem,
    claimCurrentAnonymousProject,
    dismissMessages,
  }
}
