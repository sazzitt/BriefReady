import { useCallback, useRef, useState } from 'react'
import { useBriefReadyApi } from '@/hooks/useBriefReadyApi'
import {
  formatDocumentApiError,
  MAX_DOCUMENT_FILE_SIZE_BYTES,
  MAX_DOCUMENTS_PER_PROJECT,
  validateDocumentFileCandidate,
} from '@/lib/document-helpers'
import type { DocumentContentResponse, DocumentSummary } from '@/types'

export interface DocumentUploadItemState {
  localId: string
  filename: string
  sizeBytes: number
  progressPct: number
  status: 'uploading' | 'completed' | 'duplicate' | 'error'
  message: string | null
}

interface UseProjectDocumentsOptions {
  projectId: string | null
  documents: DocumentSummary[]
  onDocumentsChange: (nextDocs: DocumentSummary[]) => void
}

/**
 * Coordinates multi-file PDF/DOCX uploads with progress, document library refreshes,
 * reprocessing, deletion, and source-attributed document content viewing.
 */
export function useProjectDocuments({
  projectId,
  documents,
  onDocumentsChange,
}: UseProjectDocumentsOptions) {
  const api = useBriefReadyApi()

  const [uploadItems, setUploadItems] = useState<DocumentUploadItemState[]>([])
  const [uploadBannerError, setUploadBannerError] = useState<string | null>(null)
  const [uploadBannerNotice, setUploadBannerNotice] = useState<string | null>(null)

  const [isRefreshingList, setIsRefreshingList] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [mutatingDocIds, setMutatingDocIds] = useState<Set<string>>(() => new Set())

  const [viewerDocId, setViewerDocId] = useState<string | null>(null)
  const [viewerTargetPage, setViewerTargetPage] = useState<number | null>(null)
  const [viewerContent, setViewerContent] = useState<DocumentContentResponse | null>(null)
  const [isLoadingViewer, setIsLoadingViewer] = useState(false)
  const [viewerError, setViewerError] = useState<string | null>(null)

  const viewerAbortRef = useRef<AbortController | null>(null)
  const uploadCounterRef = useRef(0)

  const markMutating = useCallback((docId: string, active: boolean) => {
    setMutatingDocIds((prev) => {
      const next = new Set(prev)
      if (active) {
        next.add(docId)
      } else {
        next.delete(docId)
      }
      return next
    })
  }, [])

  const upsertDocument = useCallback(
    (doc: DocumentSummary) => {
      const existingIdx = documents.findIndex((item) => item.id === doc.id)
      if (existingIdx >= 0) {
        const next = [...documents]
        next[existingIdx] = doc
        onDocumentsChange(next)
      } else {
        onDocumentsChange([doc, ...documents])
      }
    },
    [documents, onDocumentsChange],
  )

  const refreshDocuments = useCallback(async () => {
    if (!projectId) {
      return
    }
    setIsRefreshingList(true)
    setListError(null)
    try {
      const res = await api.listProjectDocuments(projectId)
      onDocumentsChange(res.documents)
    } catch (err) {
      setListError(formatDocumentApiError(err, 'Failed to refresh project documents.'))
    } finally {
      setIsRefreshingList(false)
    }
  }, [api, onDocumentsChange, projectId])

  const uploadFiles = useCallback(
    async (files: File[]) => {
      if (!projectId || files.length === 0) {
        return
      }
      setUploadBannerError(null)
      setUploadBannerNotice(null)

      if (documents.length >= MAX_DOCUMENTS_PER_PROJECT) {
        setUploadBannerError(
          `Maximum of ${MAX_DOCUMENTS_PER_PROJECT} documents per project reached. Remove a document before uploading more.`,
        )
        return
      }

      let currentDocs = [...documents]
      let duplicateCount = 0
      let completedCount = 0
      let attentionCount = 0
      const batchErrors: string[] = []

      for (const file of files) {
        const validation = validateDocumentFileCandidate(file, MAX_DOCUMENT_FILE_SIZE_BYTES)
        uploadCounterRef.current += 1
        const localId = `upload-${uploadCounterRef.current}`

        if (!validation.valid) {
          batchErrors.push(validation.error)
          setUploadItems((prev) => [
            {
              localId,
              filename: file.name || 'Unnamed file',
              sizeBytes: file.size,
              progressPct: 0,
              status: 'error',
              message: validation.error,
            },
            ...prev.slice(0, 7),
          ])
          continue
        }

        setUploadItems((prev) => [
          {
            localId,
            filename: validation.filename,
            sizeBytes: file.size,
            progressPct: 10,
            status: 'uploading',
            message: 'Uploading and extracting text…',
          },
          ...prev.slice(0, 7),
        ])

        try {
          const uploaded = await api.uploadProjectDocument(projectId, file, {
            filename: validation.filename,
            onUploadProgress: (pct) => {
              setUploadItems((prev) =>
                prev.map((item) =>
                  item.localId === localId ? { ...item, progressPct: pct } : item,
                ),
              )
            },
          })

          const idx = currentDocs.findIndex((item) => item.id === uploaded.id)
          if (idx >= 0) {
            currentDocs[idx] = uploaded
          } else {
            currentDocs = [uploaded, ...currentDocs]
          }
          onDocumentsChange(currentDocs)

          if (uploaded.deduplicated) {
            duplicateCount += 1
          } else if (uploaded.extraction_status === 'COMPLETED') {
            completedCount += 1
          } else {
            attentionCount += 1
          }

          const itemStatus = uploaded.deduplicated
            ? 'duplicate'
            : uploaded.extraction_status === 'FAILED' || uploaded.extraction_status === 'UNSUPPORTED'
              ? 'error'
              : 'completed'
          const itemMessage = uploaded.deduplicated
            ? 'Already uploaded in this project (duplicate skipped).'
            : uploaded.error_message ||
              (uploaded.extraction_status === 'COMPLETED'
                ? 'Extracted successfully.'
                : `Status: ${uploaded.extraction_status}`)

          setUploadItems((prev) =>
            prev.map((item) =>
              item.localId === localId
                ? {
                    ...item,
                    progressPct: 100,
                    status: itemStatus,
                    message: itemMessage,
                  }
                : item,
            ),
          )
        } catch (err) {
          const errMsg = formatDocumentApiError(err, `Failed to upload "${validation.filename}".`)
          batchErrors.push(errMsg)
          setUploadItems((prev) =>
            prev.map((item) =>
              item.localId === localId
                ? { ...item, progressPct: 0, status: 'error', message: errMsg }
                : item,
            ),
          )
        }
      }

      if (batchErrors.length > 0) {
        setUploadBannerError(batchErrors[0])
      }
      const noticeParts: string[] = []
      if (completedCount > 0) {
        noticeParts.push(`${completedCount} document(s) extracted and ready for analysis.`)
      }
      if (duplicateCount > 0) {
        noticeParts.push(`${duplicateCount} identical duplicate(s) already attached.`)
      }
      if (attentionCount > 0) {
        noticeParts.push(`${attentionCount} document(s) require OCR or attention.`)
      }
      if (noticeParts.length > 0) {
        setUploadBannerNotice(noticeParts.join(' '))
      }
    },
    [api, documents, onDocumentsChange, projectId],
  )

  const refreshDocumentStatus = useCallback(
    async (documentId: string) => {
      if (!projectId) {
        return
      }
      markMutating(documentId, true)
      setListError(null)
      try {
        const updated = await api.getProjectDocumentStatus(projectId, documentId)
        upsertDocument(updated)
      } catch (err) {
        setListError(formatDocumentApiError(err, 'Failed to refresh document status.'))
      } finally {
        markMutating(documentId, false)
      }
    },
    [api, markMutating, projectId, upsertDocument],
  )

  const reprocessDocument = useCallback(
    async (documentId: string) => {
      if (!projectId) {
        return
      }
      markMutating(documentId, true)
      setListError(null)
      setUploadBannerNotice(null)
      try {
        const updated = await api.reprocessProjectDocument(projectId, documentId)
        upsertDocument(updated)
        if (viewerDocId === documentId) {
          const freshContent = await api.getProjectDocumentContent(projectId, documentId)
          setViewerContent(freshContent)
        }
        setUploadBannerNotice(
          updated.extraction_status === 'COMPLETED'
            ? `"${updated.filename}" reprocessed cleanly and is ready for analysis.`
            : `"${updated.filename}" finished reprocessing with status ${updated.extraction_status}.`,
        )
      } catch (err) {
        setListError(formatDocumentApiError(err, 'Failed to reprocess document.'))
      } finally {
        markMutating(documentId, false)
      }
    },
    [api, markMutating, projectId, upsertDocument, viewerDocId],
  )

  const deleteDocument = useCallback(
    async (documentId: string) => {
      if (!projectId) {
        return
      }
      markMutating(documentId, true)
      setListError(null)
      try {
        await api.deleteProjectDocument(projectId, documentId)
        onDocumentsChange(documents.filter((doc) => doc.id !== documentId))
        if (viewerDocId === documentId) {
          viewerAbortRef.current?.abort()
          setViewerDocId(null)
          setViewerContent(null)
          setViewerError(null)
        }
        setUploadBannerNotice('Document and its private copy removed.')
      } catch (err) {
        setListError(formatDocumentApiError(err, 'Failed to delete document.'))
      } finally {
        markMutating(documentId, false)
      }
    },
    [api, documents, markMutating, onDocumentsChange, projectId, viewerDocId],
  )

  const openDocumentViewer = useCallback(
    async (documentId: string, targetPage: number | null = null) => {
      if (!projectId) {
        return
      }
      viewerAbortRef.current?.abort()
      const controller = new AbortController()
      viewerAbortRef.current = controller

      setViewerDocId(documentId)
      setViewerTargetPage(targetPage)
      setIsLoadingViewer(true)
      setViewerError(null)
      setViewerContent(null)

      try {
        const content = await api.getProjectDocumentContent(
          projectId,
          documentId,
          controller.signal,
        )
        if (!controller.signal.aborted) {
          setViewerContent(content)
          upsertDocument(content.document)
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setViewerError(formatDocumentApiError(err, 'Failed to load extracted document content.'))
        }
      } finally {
        if (!controller.signal.aborted) {
          setIsLoadingViewer(false)
        }
      }
    },
    [api, projectId, upsertDocument],
  )

  const closeDocumentViewer = useCallback(() => {
    viewerAbortRef.current?.abort()
    setViewerDocId(null)
    setViewerTargetPage(null)
    setViewerContent(null)
    setViewerError(null)
  }, [])

  return {
    uploadItems,
    uploadBannerError,
    uploadBannerNotice,
    clearUploadFeedback: () => {
      setUploadBannerError(null)
      setUploadBannerNotice(null)
    },
    clearUploadHistory: () => setUploadItems([]),
    isRefreshingList,
    listError,
    mutatingDocIds,
    uploadFiles,
    refreshDocuments,
    refreshDocumentStatus,
    reprocessDocument,
    deleteDocument,
    viewerState: {
      isOpen: viewerDocId !== null,
      documentId: viewerDocId,
      targetPage: viewerTargetPage,
      content: viewerContent,
      isLoading: isLoadingViewer,
      error: viewerError,
    },
    openDocumentViewer,
    closeDocumentViewer,
  }
}
