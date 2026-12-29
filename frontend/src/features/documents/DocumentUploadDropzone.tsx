import { useId, useRef, useState, type ChangeEvent, type DragEvent } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Info,
  Loader2,
  Upload,
  X,
} from 'lucide-react'
import type { DocumentUploadItemState } from '@/hooks/useProjectDocuments'
import {
  formatFileSizeBytes,
  MAX_DOCUMENT_FILE_SIZE_BYTES,
  MAX_DOCUMENTS_PER_PROJECT,
} from '@/lib/document-helpers'
import { cn } from '@/lib/utils'

interface DocumentUploadDropzoneProps {
  disabled?: boolean
  existingCount?: number
  uploadItems?: DocumentUploadItemState[]
  bannerError?: string | null
  bannerNotice?: string | null
  onClearFeedback?: () => void
  onFilesSelected: (files: File[]) => Promise<void> | void
  stagedFiles?: File[]
  onRemoveStagedFile?: (index: number) => void
  compact?: boolean
}

/**
 * Accessible PDF and DOCX drag-and-drop / file picker uploader supporting both
 * immediate project upload and pre-creation staged queue mode.
 */
export function DocumentUploadDropzone({
  disabled = false,
  existingCount = 0,
  uploadItems = [],
  bannerError = null,
  bannerNotice = null,
  onClearFeedback,
  onFilesSelected,
  stagedFiles,
  onRemoveStagedFile,
  compact = false,
}: DocumentUploadDropzoneProps) {
  const inputId = useId()
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [isDragging, setIsDragging] = useState(false)

  const handleFileList = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || disabled) {
      return
    }
    const picked = Array.from(fileList)
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
    void onFilesSelected(picked)
  }

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    handleFileList(event.target.files)
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    if (!disabled) {
      setIsDragging(true)
    }
  }

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setIsDragging(false)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setIsDragging(false)
    handleFileList(event.dataTransfer.files)
  }

  const activeUploading = uploadItems.some((item) => item.status === 'uploading')
  const remainingSlots = Math.max(0, MAX_DOCUMENTS_PER_PROJECT - existingCount)

  return (
    <div className="flex flex-col gap-3">
      <div
        onDragOver={handleDragOver}
        onDragEnter={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={cn(
          'flex flex-col items-center justify-center rounded-[18px] border border-dashed text-center transition-colors',
          compact ? 'gap-2.5 p-4' : 'gap-3 p-6',
          isDragging
            ? 'border-champagne bg-champagne-soft/45'
            : 'border-outline/90 bg-ivory-high/65 hover:border-champagne hover:bg-champagne-soft/25',
          disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer',
        )}
        onClick={() => {
          if (!disabled) {
            fileInputRef.current?.click()
          }
        }}
        onKeyDown={(event) => {
          if ((event.key === 'Enter' || event.key === ' ') && !disabled) {
            event.preventDefault()
            fileInputRef.current?.click()
          }
        }}
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-label="Upload PDF or DOCX client documents"
      >
        <input
          ref={fileInputRef}
          id={inputId}
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          multiple
          disabled={disabled}
          onChange={handleInputChange}
          className="sr-only"
        />

        <span className="inline-flex size-11 items-center justify-center rounded-full bg-sidebar text-champagne shadow-[0_6px_16px_rgba(23,23,23,0.16)]">
          {activeUploading ? (
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          ) : (
            <Upload className="size-4" aria-hidden="true" />
          )}
        </span>

        <div className="space-y-1">
          <p className="text-[13px] font-medium text-ink">
            Drop client PDF or DOCX files here, or{' '}
            <span className="underline decoration-champagne underline-offset-2">
              browse files
            </span>
          </p>
          <p className="text-[12px] text-ink-muted">
            Supports multiple PDF &amp; Word (.docx) specs · Max{' '}
            {formatFileSizeBytes(MAX_DOCUMENT_FILE_SIZE_BYTES)} per file ·{' '}
            {remainingSlots} slot(s) remaining
          </p>
        </div>
      </div>

      {bannerError ? (
        <div
          role="alert"
          className="flex items-start justify-between gap-2 rounded-[12px] border border-crimson/30 bg-crimson-bg px-3.5 py-2.5 text-[12px] text-crimson-fg"
        >
          <span className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span className="break-words">{bannerError}</span>
          </span>
          {onClearFeedback ? (
            <button
              type="button"
              onClick={onClearFeedback}
              aria-label="Dismiss upload error"
              className="rounded-full p-0.5 hover:bg-ivory/60"
            >
              <X className="size-3.5" aria-hidden="true" />
            </button>
          ) : null}
        </div>
      ) : null}

      {bannerNotice ? (
        <div className="flex items-start justify-between gap-2 rounded-[12px] border border-olive/30 bg-olive-bg px-3.5 py-2.5 text-[12px] text-olive-fg">
          <span className="flex items-start gap-2">
            <CheckCircle2 className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span className="break-words">{bannerNotice}</span>
          </span>
          {onClearFeedback ? (
            <button
              type="button"
              onClick={onClearFeedback}
              aria-label="Dismiss upload notice"
              className="rounded-full p-0.5 hover:bg-ivory/60"
            >
              <X className="size-3.5" aria-hidden="true" />
            </button>
          ) : null}
        </div>
      ) : null}

      {uploadItems.length > 0 ? (
        <ul className="space-y-2" aria-label="Document upload progress">
          {uploadItems.map((item) => (
            <li
              key={item.localId}
              className="rounded-[12px] border border-outline bg-ivory px-3.5 py-2.5 text-[12px]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="min-w-0 truncate font-medium text-ink">{item.filename}</span>
                <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                  {formatFileSizeBytes(item.sizeBytes)}
                  {item.status === 'uploading' ? ` · ${item.progressPct}%` : ''}
                </span>
              </div>
              {item.status === 'uploading' ? (
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-cream-low">
                  <div
                    className="h-full bg-champagne transition-all"
                    style={{ width: `${Math.max(8, item.progressPct)}%` }}
                  />
                </div>
              ) : null}
              {item.message ? (
                <p
                  className={cn(
                    'mt-1 break-words text-[11px]',
                    item.status === 'error'
                      ? 'text-crimson-fg'
                      : item.status === 'duplicate'
                        ? 'text-terracotta-fg'
                        : 'text-olive-fg',
                  )}
                >
                  {item.message}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {stagedFiles && stagedFiles.length > 0 ? (
        <div className="rounded-[14px] border border-outline bg-ivory p-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="text-[12px] font-medium text-ink">
              Staged for upload &amp; analysis ({stagedFiles.length})
            </span>
            <span className="inline-flex items-center gap-1 text-[11px] text-ink-muted">
              <Info className="size-3" aria-hidden="true" />
              Uploaded automatically when analysis starts
            </span>
          </div>
          <ul className="space-y-1.5">
            {stagedFiles.map((file, index) => {
              const extLabel = file.name.toLowerCase().endsWith('.docx') ? 'DOCX' : 'PDF'
              return (
                <li
                  key={`${file.name}-${file.size}-${index}`}
                  className="flex items-center justify-between gap-2 rounded-[12px] border border-outline-soft bg-ivory-high px-3 py-2 text-[12px]"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <FileText className="size-3.5 shrink-0 text-terracotta" aria-hidden="true" />
                    <span className="truncate font-medium text-ink">{file.name}</span>
                    <span className="rounded-full border border-outline bg-cream px-2 py-0.5 font-mono text-[10px] text-ink-muted">
                      {extLabel}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                      {formatFileSizeBytes(file.size)}
                    </span>
                  </div>
                  {onRemoveStagedFile ? (
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={(event) => {
                        event.stopPropagation()
                        onRemoveStagedFile(index)
                      }}
                      aria-label={`Remove ${file.name}`}
                      className="rounded-full p-1 text-ink-muted transition-colors hover:bg-cream hover:text-crimson-fg disabled:opacity-50"
                    >
                      <X className="size-3.5" aria-hidden="true" />
                    </button>
                  ) : null}
                </li>
              )
            })}
          </ul>
        </div>
      ) : null}
    </div>
  )
}
