import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '@/hooks/useAuth'
import { useBriefReadyApi } from '@/hooks/useBriefReadyApi'
import {
  advancePipelineStageByElapsed,
  createIdleAnalysisProgress,
  type AnalysisProgressState,
} from '@/lib/analysis-progress'
import {
  executeExistingProjectRegeneration,
  executeNewProjectGeneration,
  type AnalysisWorkflowCallbacks,
} from '@/lib/analysis-workflow'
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
  const {
    status: authStatus,
    isDemoSession,
    user,
    consumePrefetchedJudgeSample,
  } = useAuth()

  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [activeWorkspace, setActiveWorkspace] = useState<ProjectWorkspace | null>(null)
  const [activeSection, setActiveSection] = useState<WorkspaceSectionId>('request-input')

  const [isLoadingWorkspace, setIsLoadingWorkspace] = useState(false)
  const [isLoadingSample, setIsLoadingSample] = useState(false)
  const [workspaceRevision, setWorkspaceRevision] = useState(0)
  const [isGenerating, setIsGenerating] = useState(false)
  const [analysisProgress, setAnalysisProgress] = useState<AnalysisProgressState>(() =>
    createIdleAnalysisProgress(),
  )
  const [isSavingBrief, setIsSavingBrief] = useState(false)
  const [isRegeneratingBrief, setIsRegeneratingBrief] = useState(false)
  const [isClaiming, setIsClaiming] = useState(false)
  const [mutatingIds, setMutatingIds] = useState<Set<string>>(() => new Set())
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)
  const [hasStoredAnonToken, setHasStoredAnonToken] = useState<boolean>(() =>
    Boolean(getStoredClaimToken()),
  )

  const isGeneratingRef = useRef(false)
  const generationAttemptRef = useRef(0)
  const generationAbortRef = useRef<AbortController | null>(null)
  const mountedRef = useRef(true)
  const progressTimerRef = useRef<number | null>(null)
  const autoLoadedDemoUserRef = useRef<string | null>(null)
  const activeDemoUserIdRef = useRef<string | null>(null)
  const activeWorkspaceId = activeWorkspace?.project.id ?? null

  const stopProgressTimer = useCallback(() => {
    if (progressTimerRef.current !== null && typeof window !== 'undefined') {
      window.clearInterval(progressTimerRef.current)
      progressTimerRef.current = null
    }
  }, [])

  const startPipelineElapsedTimer = useCallback(
    (attemptId: number) => {
      stopProgressTimer()
      if (typeof window === 'undefined') {
        return
      }
      const startedAtMs = Date.now()
      progressTimerRef.current = window.setInterval(() => {
        if (!mountedRef.current || generationAttemptRef.current !== attemptId) {
          stopProgressTimer()
          return
        }
        const elapsedSec = Math.floor((Date.now() - startedAtMs) / 1000)
        setAnalysisProgress((prev) => advancePipelineStageByElapsed(prev, elapsedSec))
      }, 1000)
    },
    [stopProgressTimer],
  )

  const cancelActiveGeneration = useCallback(() => {
    generationAttemptRef.current += 1
    if (generationAbortRef.current) {
      generationAbortRef.current.abort()
      generationAbortRef.current = null
    }
    stopProgressTimer()
    if (isGeneratingRef.current) {
      isGeneratingRef.current = false
      if (mountedRef.current) {
        setIsGenerating(false)
      }
    }
  }, [stopProgressTimer])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      cancelActiveGeneration()
    }
  }, [cancelActiveGeneration])

  const resetAnalysisProgress = useCallback(() => {
    stopProgressTimer()
    setAnalysisProgress(createIdleAnalysisProgress())
  }, [stopProgressTimer])

  const buildWorkflowCallbacks = useCallback(
    (attemptId: number): AnalysisWorkflowCallbacks => {
      const isCurrentAttempt = () =>
        mountedRef.current && generationAttemptRef.current === attemptId

      return {
        isCurrentAttempt,
        startPipelineTimer: () => {
          if (isCurrentAttempt()) {
            startPipelineElapsedTimer(attemptId)
          }
        },
        stopPipelineTimer: () => {
          stopProgressTimer()
        },
        onStartGeneration: (initialProgress) => {
          setIsGenerating(true)
          setErrorMessage(null)
          setInfoMessage(null)
          setAnalysisProgress(initialProgress)
        },
        onUpdateProgress: (updater) => {
          if (isCurrentAttempt()) {
            setAnalysisProgress(updater)
          }
        },
        onPersistClaimToken: (claimToken) => {
          setStoredClaimToken(claimToken)
          if (mountedRef.current) {
            setHasStoredAnonToken(true)
          }
        },
        onApplyCompletedWorkspace: ({
          workspace,
          infoMessage: nextInfo,
          warningMessage,
          nextSection,
        }) => {
          if (!isCurrentAttempt()) {
            return
          }
          setActiveWorkspace(workspace)
          setProjects((prev) => upsertProjectSummary(prev, workspace.project))
          setActiveSection(nextSection)
          if (warningMessage) {
            setErrorMessage(warningMessage)
          }
          setInfoMessage(nextInfo)
        },
        onApplyPartialDraft: ({ project, documents, errorMessage: partialErr }) => {
          if (!isCurrentAttempt()) {
            return
          }
          setActiveWorkspace({
            project,
            current_analysis_run: null,
            clarifications: [],
            current_brief: null,
            deliverables: [],
            documents,
          })
          setProjects((prev) => upsertProjectSummary(prev, project))
          setErrorMessage(partialErr)
        },
        onFailGeneration: (errText) => {
          if (isCurrentAttempt()) {
            setErrorMessage(errText)
          }
        },
        onFinishGeneration: () => {
          if (generationAttemptRef.current === attemptId) {
            generationAbortRef.current = null
            isGeneratingRef.current = false
            if (mountedRef.current) {
              setIsGenerating(false)
            }
          }
        },
        formatUploadError: formatDocumentApiError,
      }
    },
    [startPipelineElapsedTimer, stopProgressTimer],
  )

  const metrics = useMemo(
    () => computeWorkspaceMetrics(activeWorkspace),
    [activeWorkspace],
  )

  const loadWorkspace = useCallback(
    async (projectId: string, nextSection?: WorkspaceSectionId) => {
      cancelActiveGeneration()
      resetAnalysisProgress()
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
    [api, cancelActiveGeneration, resetAnalysisProgress],
  )

  useEffect(() => {
    if (authStatus === 'loading') {
      return
    }
    if (isDemoSession && !activeWorkspaceId) {
      // Wait for ShopEase single-shot auto-load so listProjects does not contend during entry.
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
          setProjects((prev) => {
            let merged = response.projects
            for (const item of prev) {
              merged = upsertProjectSummary(merged, item)
            }
            return merged
          })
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
  }, [api, authStatus, isDemoSession, activeWorkspaceId])

  const startNewProject = useCallback(() => {
    cancelActiveGeneration()
    resetAnalysisProgress()
    setActiveWorkspace(null)
    setActiveSection('request-input')
    setErrorMessage(null)
    setInfoMessage(null)
  }, [cancelActiveGeneration, resetAnalysisProgress])

  const submitNewRequest = useCallback(
    async (payload: ClientRequest, stagedFiles: File[] = []): Promise<boolean> => {
      if (isGeneratingRef.current) {
        return false
      }
      isGeneratingRef.current = true
      const attemptId = ++generationAttemptRef.current
      const controller = new AbortController()
      generationAbortRef.current = controller
      return executeNewProjectGeneration({
        api,
        payload,
        stagedFiles,
        signal: controller.signal,
        callbacks: buildWorkflowCallbacks(attemptId),
      })
    },
    [api, buildWorkflowCallbacks],
  )

  const regenerateExistingProject = useCallback(
    async (payload?: ClientRequest): Promise<boolean> => {
      if (!activeWorkspace || isGeneratingRef.current) {
        return false
      }
      isGeneratingRef.current = true
      const attemptId = ++generationAttemptRef.current
      const controller = new AbortController()
      generationAbortRef.current = controller
      return executeExistingProjectRegeneration({
        api,
        projectId: activeWorkspace.project.id,
        payload,
        signal: controller.signal,
        callbacks: buildWorkflowCallbacks(attemptId),
      })
    },
    [api, activeWorkspace, buildWorkflowCallbacks],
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

  const loadJudgeSampleProject = useCallback(async () => {
    if (isLoadingSample || isGeneratingRef.current) {
      return
    }
    cancelActiveGeneration()
    resetAnalysisProgress()
    setIsLoadingSample(true)
    setErrorMessage(null)
    setInfoMessage(null)
    try {
      const res = await api.loadJudgeSampleProject()
      const hasGenerated =
        res.workspace.current_brief !== null && res.workspace.current_analysis_run !== null
      setActiveWorkspace(res.workspace)
      setWorkspaceRevision((rev) => rev + 1)
      setProjects((prev) => upsertProjectSummary(prev, res.workspace.project))
      setActiveSection(hasGenerated ? 'results-dashboard' : 'request-input')
      setInfoMessage(
        hasGenerated
          ? `ShopEase sample project & brief ready with verified ${res.sample_pdf_filename}.`
          : res.reused_project
            ? `Loaded existing ShopEase sample project with verified ${res.sample_pdf_filename}.`
            : `Created ShopEase sample project and extracted ${res.sample_pdf_filename}.`,
      )
    } catch (err) {
      setErrorMessage(formatErrorMessage(err, 'Failed to load ShopEase sample project.'))
    } finally {
      setIsLoadingSample(false)
    }
  }, [api, cancelActiveGeneration, isLoadingSample, resetAnalysisProgress])

  useEffect(() => {
    activeDemoUserIdRef.current =
      authStatus === 'authenticated' && isDemoSession ? (user?.id ?? null) : null
    if (authStatus !== 'authenticated' || !isDemoSession || !user?.id) {
      autoLoadedDemoUserRef.current = null
      return
    }
    if (autoLoadedDemoUserRef.current === user.id) {
      return
    }
    const targetUserId = user.id
    autoLoadedDemoUserRef.current = targetUserId

    const pendingPrefetch = consumePrefetchedJudgeSample?.(targetUserId) ?? null
    const samplePromise = pendingPrefetch ?? api.loadJudgeSampleProject()

    void Promise.resolve().then(() => {
      if (mountedRef.current && activeDemoUserIdRef.current === targetUserId) {
        setIsLoadingSample(true)
        setErrorMessage(null)
      }
    })

    samplePromise
      .then((res) => {
        if (!mountedRef.current || activeDemoUserIdRef.current !== targetUserId) {
          return
        }
        const hasGenerated =
          res.workspace.current_brief !== null && res.workspace.current_analysis_run !== null
        setActiveWorkspace(res.workspace)
        setWorkspaceRevision((rev) => rev + 1)
        setProjects((prev) => upsertProjectSummary(prev, res.workspace.project))
        setActiveSection(hasGenerated ? 'results-dashboard' : 'request-input')
        setInfoMessage(
          hasGenerated
            ? `ShopEase sample project & brief ready with verified ${res.sample_pdf_filename}.`
            : `Loaded ShopEase sample project with verified ${res.sample_pdf_filename}.`,
        )
      })
      .catch((err) => {
        if (!mountedRef.current || activeDemoUserIdRef.current !== targetUserId) {
          return
        }
        if (!(err instanceof DOMException && err.name === 'AbortError')) {
          setErrorMessage(formatErrorMessage(err, 'Failed to load ShopEase sample project.'))
        }
      })
      .finally(() => {
        if (mountedRef.current) {
          setIsLoadingSample(false)
        }
      })
  }, [authStatus, isDemoSession, user?.id, consumePrefetchedJudgeSample, api])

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
    isLoadingSample,
    workspaceRevision,
    isGenerating,
    analysisProgress,
    isSavingBrief,
    isRegeneratingBrief,
    isClaiming,
    mutatingIds,
    errorMessage,
    infoMessage,
    setActiveSection,
    startNewProject,
    loadWorkspace,
    loadJudgeSampleProject,
    resetAnalysisProgress,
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
