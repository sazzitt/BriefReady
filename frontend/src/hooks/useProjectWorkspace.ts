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
  computeWorkspaceMetrics,
  upsertProjectSummary,
  type WorkspaceSectionId,
} from '@/lib/workspace-helpers'
import { BriefReadyApiError } from '@/services'
import type {
  ClientRequest,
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
    async (payload: ClientRequest) => {
      setIsGenerating(true)
      setErrorMessage(null)
      setInfoMessage(null)
      try {
        const response = await api.createAndGenerateProject(payload)
        if (response.claim_token) {
          setStoredClaimToken(response.claim_token)
          setHasStoredAnonToken(true)
        }
        setActiveWorkspace(response.workspace)
        setProjects((prev) => upsertProjectSummary(prev, response.workspace.project))
        setActiveSection('results-dashboard')
        setInfoMessage('Analysis, project brief, and deliverables generated.')
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to generate project workspace.'))
      } finally {
        setIsGenerating(false)
      }
    },
    [api],
  )

  const regenerateExistingProject = useCallback(
    async (payload: ClientRequest) => {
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
        setInfoMessage('Project workspace updated with a new analysis snapshot.')
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to re-analyze project.'))
      } finally {
        setIsGenerating(false)
      }
    },
    [api, activeWorkspace],
  )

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
    async (brief: ProjectBrief) => {
      if (!activeWorkspace) {
        return
      }
      setIsSavingBrief(true)
      setErrorMessage(null)
      setInfoMessage(null)
      try {
        const saved = await api.saveEditedBrief(activeWorkspace.project.id, { brief })
        setActiveWorkspace((prev) => (prev ? applyUpdatedBrief(prev, saved) : prev))
        setProjects((prev) =>
          prev.map((item) =>
            item.id === activeWorkspace.project.id
              ? { ...item, title: saved.brief.title }
              : item,
          ),
        )
        setInfoMessage(`Saved project brief v${saved.version}.`)
      } catch (err) {
        setErrorMessage(formatErrorMessage(err, 'Failed to save project brief edits.'))
      } finally {
        setIsSavingBrief(false)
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
    regenerateBriefFromClarifications,
    toggleDeliverableItem,
    claimCurrentAnonymousProject,
    dismissMessages,
  }
}
