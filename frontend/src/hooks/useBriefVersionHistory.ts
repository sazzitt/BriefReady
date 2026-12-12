import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useBriefReadyApi } from '@/hooks/useBriefReadyApi'
import {
  formatBriefVersionError,
  getRestoreOutcomeMessage,
  pickDefaultCompareVersions,
} from '@/lib/brief-version-helpers'
import type {
  BriefVersionComparison,
  BriefVersionDetail,
  BriefVersionSummary,
} from '@/types'

const DEFAULT_PAGE_LIMIT = 20

export type VersionHistoryMode = 'timeline' | 'compare'

interface UseBriefVersionHistoryOptions {
  projectId: string | null
  currentBriefVersion: number | null
  isOpen: boolean
  onBriefRestored: (restored: BriefVersionDetail) => Promise<void> | void
}

/**
 * Manages brief version list pagination, historical snapshot reading,
 * structured comparison loading, and version restoration for the active project.
 */
export function useBriefVersionHistory({
  projectId,
  currentBriefVersion,
  isOpen,
  onBriefRestored,
}: UseBriefVersionHistoryOptions) {
  const api = useBriefReadyApi()

  const [mode, setMode] = useState<VersionHistoryMode>('timeline')
  const [listState, setListState] = useState<{
    projectId: string | null
    loadedKey: string | null
    versions: BriefVersionSummary[]
    total: number
    currentVersion: number | null
  }>({
    projectId: null,
    loadedKey: null,
    versions: [],
    total: 0,
    currentVersion: null,
  })
  const [isManualLoadingList, setIsManualLoadingList] = useState(false)
  const [isLoadingMore, setIsLoadingMore] = useState(false)
  const [listErrorState, setListErrorState] = useState<{
    projectId: string | null
    message: string | null
  }>({ projectId: null, message: null })

  const [selectedVersionState, setSelectedVersionState] = useState<{
    projectId: string | null
    version: number | null
  }>({ projectId: null, version: null })
  const [detailState, setDetailState] = useState<{
    projectId: string | null
    detail: BriefVersionDetail | null
  }>({ projectId: null, detail: null })
  const [isLoadingDetail, setIsLoadingDetail] = useState(false)
  const [detailErrorState, setDetailErrorState] = useState<{
    projectId: string | null
    message: string | null
  }>({ projectId: null, message: null })

  const [compareSelection, setCompareSelection] = useState<{
    projectId: string | null
    fromVersion: number | null
    toVersion: number | null
  }>({ projectId: null, fromVersion: null, toVersion: null })
  const [comparisonState, setComparisonState] = useState<{
    key: string | null
    data: BriefVersionComparison | null
  }>({ key: null, data: null })
  const [isManualLoadingComparison, setIsManualLoadingComparison] = useState(false)
  const [compareErrorState, setCompareErrorState] = useState<{
    key: string | null
    message: string | null
  }>({ key: null, message: null })

  const [isRestoring, setIsRestoring] = useState(false)
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [restoreNotice, setRestoreNotice] = useState<string | null>(null)

  const detailAbortRef = useRef<AbortController | null>(null)
  const compareAbortRef = useRef<AbortController | null>(null)

  const versions = useMemo(
    () => (listState.projectId === projectId ? listState.versions : []),
    [listState.projectId, listState.versions, projectId],
  )
  const totalVersions = listState.projectId === projectId ? listState.total : 0
  const currentVersionNumber =
    listState.projectId === projectId && listState.currentVersion !== null
      ? listState.currentVersion
      : currentBriefVersion
  const listError = listErrorState.projectId === projectId ? listErrorState.message : null

  const selectedVersionNumber =
    selectedVersionState.projectId === projectId ? selectedVersionState.version : null
  const selectedDetail =
    detailState.projectId === projectId ? detailState.detail : null
  const detailError =
    detailErrorState.projectId === projectId ? detailErrorState.message : null

  const compareFromVersion =
    compareSelection.projectId === projectId ? compareSelection.fromVersion : null
  const compareToVersion =
    compareSelection.projectId === projectId ? compareSelection.toVersion : null

  const desiredListKey = projectId
    ? `${projectId}:${currentBriefVersion ?? 'none'}`
    : null
  const isInitialListPending =
    Boolean(isOpen && projectId && desiredListKey) &&
    listState.loadedKey !== desiredListKey &&
    listError === null
  const isLoadingList = isManualLoadingList || isInitialListPending

  const desiredCompareKey =
    projectId && compareFromVersion !== null && compareToVersion !== null
      ? `${projectId}:${compareFromVersion}:${compareToVersion}`
      : null
  const comparison =
    desiredCompareKey && comparisonState.key === desiredCompareKey
      ? comparisonState.data
      : null
  const compareError =
    desiredCompareKey && compareErrorState.key === desiredCompareKey
      ? compareErrorState.message
      : null
  const isInitialComparePending =
    Boolean(isOpen && mode === 'compare' && desiredCompareKey) &&
    comparisonState.key !== desiredCompareKey &&
    compareError === null
  const isLoadingComparison = isManualLoadingComparison || isInitialComparePending

  const loadDetail = useCallback(
    async (versionRef: number, useCurrentEndpoint = false) => {
      if (!projectId) {
        return
      }
      detailAbortRef.current?.abort()
      const controller = new AbortController()
      detailAbortRef.current = controller

      setSelectedVersionState({ projectId, version: versionRef })
      setIsLoadingDetail(true)
      setDetailErrorState({ projectId, message: null })

      try {
        const detail = useCurrentEndpoint
          ? await api.getCurrentBriefVersion(projectId, controller.signal)
          : await api.getBriefVersion(projectId, versionRef, controller.signal)
        if (!controller.signal.aborted) {
          setDetailState({ projectId, detail })
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setDetailErrorState({
            projectId,
            message: formatBriefVersionError(err, 'Failed to load brief version snapshot.'),
          })
        }
      } finally {
        if (!controller.signal.aborted) {
          setIsLoadingDetail(false)
        }
      }
    },
    [api, projectId],
  )

  const fetchAndApplyList = useCallback(
    async (
      targetProjectId: string,
      listKey: string,
      preferredSelectedVersion?: number | null,
      signal?: AbortSignal,
    ) => {
      const response = await api.listBriefVersions(
        targetProjectId,
        { limit: DEFAULT_PAGE_LIMIT, offset: 0 },
        signal,
      )
      if (signal?.aborted) {
        return
      }

      setListState({
        projectId: targetProjectId,
        loadedKey: listKey,
        versions: response.versions,
        total: response.total,
        currentVersion: response.current_version,
      })
      setListErrorState({ projectId: targetProjectId, message: null })

      const targetVersion =
        preferredSelectedVersion ??
        response.current_version ??
        response.versions[0]?.version ??
        null

      if (targetVersion !== null) {
        void loadDetail(
          targetVersion,
          response.current_version !== null && targetVersion === response.current_version,
        )
      } else {
        setSelectedVersionState({ projectId: targetProjectId, version: null })
        setDetailState({ projectId: targetProjectId, detail: null })
      }

      const defaultPair = pickDefaultCompareVersions(response.versions)
      if (defaultPair) {
        setCompareSelection((prev) => {
          const sameProject = prev.projectId === targetProjectId
          const validFrom =
            sameProject &&
            prev.fromVersion !== null &&
            response.versions.some((v) => v.version === prev.fromVersion)
              ? prev.fromVersion
              : defaultPair.fromVersion
          const validTo =
            sameProject &&
            prev.toVersion !== null &&
            response.versions.some((v) => v.version === prev.toVersion)
              ? prev.toVersion
              : defaultPair.toVersion
          return {
            projectId: targetProjectId,
            fromVersion: validFrom,
            toVersion: validTo,
          }
        })
      }
    },
    [api, loadDetail],
  )

  useEffect(() => {
    if (!isOpen || !projectId || !desiredListKey) {
      return
    }
    const controller = new AbortController()
    let active = true

    api
      .listBriefVersions(projectId, { limit: DEFAULT_PAGE_LIMIT, offset: 0 }, controller.signal)
      .then((response) => {
        if (!active || controller.signal.aborted) {
          return
        }
        setListState({
          projectId,
          loadedKey: desiredListKey,
          versions: response.versions,
          total: response.total,
          currentVersion: response.current_version,
        })
        setListErrorState({ projectId, message: null })

        const targetVersion =
          response.current_version ?? response.versions[0]?.version ?? null

        if (targetVersion !== null) {
          void loadDetail(
            targetVersion,
            response.current_version !== null && targetVersion === response.current_version,
          )
        } else {
          setSelectedVersionState({ projectId, version: null })
          setDetailState({ projectId, detail: null })
        }

        const defaultPair = pickDefaultCompareVersions(response.versions)
        if (defaultPair) {
          setCompareSelection((prev) => {
            const sameProject = prev.projectId === projectId
            const validFrom =
              sameProject &&
              prev.fromVersion !== null &&
              response.versions.some((v) => v.version === prev.fromVersion)
                ? prev.fromVersion
                : defaultPair.fromVersion
            const validTo =
              sameProject &&
              prev.toVersion !== null &&
              response.versions.some((v) => v.version === prev.toVersion)
                ? prev.toVersion
                : defaultPair.toVersion
            return {
              projectId,
              fromVersion: validFrom,
              toVersion: validTo,
            }
          })
        }
      })
      .catch((err) => {
        if (active && !controller.signal.aborted) {
          setListErrorState({
            projectId,
            message: formatBriefVersionError(err, 'Failed to load brief version history.'),
          })
        }
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [api, isOpen, projectId, desiredListKey, loadDetail])

  useEffect(() => {
    if (
      !isOpen ||
      mode !== 'compare' ||
      !projectId ||
      compareFromVersion === null ||
      compareToVersion === null ||
      !desiredCompareKey
    ) {
      return
    }
    const controller = new AbortController()
    let active = true

    api
      .compareBriefVersions(projectId, compareFromVersion, compareToVersion, controller.signal)
      .then((diff) => {
        if (active && !controller.signal.aborted) {
          setComparisonState({ key: desiredCompareKey, data: diff })
          setCompareErrorState({ key: desiredCompareKey, message: null })
        }
      })
      .catch((err) => {
        if (active && !controller.signal.aborted) {
          setCompareErrorState({
            key: desiredCompareKey,
            message: formatBriefVersionError(err, 'Failed to compare selected versions.'),
          })
        }
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [api, isOpen, mode, projectId, compareFromVersion, compareToVersion, desiredCompareKey])

  const reloadVersions = useCallback(
    async (preferredSelectedVersion?: number | null) => {
      if (!projectId || !desiredListKey) {
        return
      }
      setIsManualLoadingList(true)
      setListErrorState({ projectId, message: null })
      try {
        await fetchAndApplyList(projectId, desiredListKey, preferredSelectedVersion)
      } catch (err) {
        setListErrorState({
          projectId,
          message: formatBriefVersionError(err, 'Failed to load brief version history.'),
        })
      } finally {
        setIsManualLoadingList(false)
      }
    },
    [desiredListKey, fetchAndApplyList, projectId],
  )

  const loadMoreVersions = useCallback(async () => {
    if (!projectId || isLoadingMore || versions.length >= totalVersions) {
      return
    }
    setIsLoadingMore(true)
    setListErrorState({ projectId, message: null })

    try {
      const response = await api.listBriefVersions(projectId, {
        limit: DEFAULT_PAGE_LIMIT,
        offset: versions.length,
      })
      setListState((prev) => {
        const baseVersions = prev.projectId === projectId ? prev.versions : []
        const seen = new Set(baseVersions.map((item) => item.version))
        const nextItems = response.versions.filter((item) => !seen.has(item.version))
        return {
          projectId,
          loadedKey: desiredListKey,
          versions: [...baseVersions, ...nextItems],
          total: response.total,
          currentVersion: response.current_version,
        }
      })
    } catch (err) {
      setListErrorState({
        projectId,
        message: formatBriefVersionError(err, 'Failed to load older versions.'),
      })
    } finally {
      setIsLoadingMore(false)
    }
  }, [api, desiredListKey, isLoadingMore, projectId, totalVersions, versions.length])

  const reloadComparison = useCallback(
    async (fromVersion: number, toVersion: number) => {
      if (!projectId) {
        return
      }
      compareAbortRef.current?.abort()
      const controller = new AbortController()
      compareAbortRef.current = controller
      const key = `${projectId}:${fromVersion}:${toVersion}`

      setIsManualLoadingComparison(true)
      setCompareErrorState({ key, message: null })

      try {
        const diff = await api.compareBriefVersions(
          projectId,
          fromVersion,
          toVersion,
          controller.signal,
        )
        if (!controller.signal.aborted) {
          setComparisonState({ key, data: diff })
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setCompareErrorState({
            key,
            message: formatBriefVersionError(err, 'Failed to compare selected versions.'),
          })
        }
      } finally {
        if (!controller.signal.aborted) {
          setIsManualLoadingComparison(false)
        }
      }
    },
    [api, projectId],
  )

  const selectVersion = useCallback(
    (versionNumber: number) => {
      setRestoreError(null)
      setRestoreNotice(null)
      setMode('timeline')
      void loadDetail(
        versionNumber,
        currentVersionNumber !== null && versionNumber === currentVersionNumber,
      )
    },
    [currentVersionNumber, loadDetail],
  )

  const setCompareFromVersion = useCallback(
    (versionNumber: number) => {
      setCompareSelection((prev) => ({
        projectId,
        fromVersion: versionNumber,
        toVersion: prev.projectId === projectId ? prev.toVersion : null,
      }))
    },
    [projectId],
  )

  const setCompareToVersion = useCallback(
    (versionNumber: number) => {
      setCompareSelection((prev) => ({
        projectId,
        fromVersion: prev.projectId === projectId ? prev.fromVersion : null,
        toVersion: versionNumber,
      }))
    },
    [projectId],
  )

  const openCompareForVersion = useCallback(
    (versionNumber: number) => {
      const targetCurrent = currentVersionNumber ?? versions[0]?.version ?? versionNumber
      const fromVal = versionNumber <= targetCurrent ? versionNumber : targetCurrent
      const toVal = versionNumber <= targetCurrent ? targetCurrent : versionNumber
      setCompareSelection({
        projectId,
        fromVersion: fromVal,
        toVersion: toVal,
      })
      setMode('compare')
    },
    [currentVersionNumber, projectId, versions],
  )

  const restoreVersion = useCallback(
    async (versionRef: number, revisionNote?: string) => {
      if (!projectId) {
        return
      }
      setIsRestoring(true)
      setRestoreError(null)
      setRestoreNotice(null)

      try {
        const previousVersion = currentVersionNumber
        const restored = await api.restoreBriefVersion(projectId, versionRef, {
          revision_note: revisionNote?.trim() ? revisionNote.trim() : null,
        })
        const outcome = getRestoreOutcomeMessage(restored, previousVersion)
        setRestoreNotice(outcome.message)
        await onBriefRestored(restored)
        await reloadVersions(restored.version)
        setMode('timeline')
      } catch (err) {
        setRestoreError(formatBriefVersionError(err, 'Failed to restore brief version.'))
      } finally {
        setIsRestoring(false)
      }
    },
    [api, currentVersionNumber, onBriefRestored, projectId, reloadVersions],
  )

  return {
    mode,
    setMode,
    versions,
    totalVersions,
    hasMoreVersions: versions.length < totalVersions,
    currentVersionNumber,
    isLoadingList,
    isLoadingMore,
    listError,
    selectedVersionNumber,
    selectedDetail,
    isLoadingDetail,
    detailError,
    compareFromVersion,
    compareToVersion,
    setCompareFromVersion,
    setCompareToVersion,
    comparison,
    isLoadingComparison,
    compareError,
    isRestoring,
    restoreError,
    restoreNotice,
    reloadVersions,
    loadMoreVersions,
    selectVersion,
    openCompareForVersion,
    reloadComparison,
    restoreVersion,
    clearRestoreFeedback: () => {
      setRestoreError(null)
      setRestoreNotice(null)
    },
  }
}
