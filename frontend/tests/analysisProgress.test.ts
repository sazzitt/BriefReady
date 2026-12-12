import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  advancePipelineStageByElapsed,
  applyDocumentUploadProgress,
  beginPipelineAnalysisStage,
  completeAnalysisProgress,
  createIdleAnalysisProgress,
  createRunningAnalysisProgress,
  failAnalysisProgress,
  formatAnalysisFailureMessage,
  getAnalysisStageLabel,
  getAnalysisStagesForWorkflow,
} from '../src/lib/analysis-progress.ts'
import { BriefReadyApiError } from '../src/services/apiClient.ts'

describe('Analysis Progress workflow stages and state transitions', () => {
  it('omits document upload and extraction stages when no supporting documents are attached', () => {
    const stages = getAnalysisStagesForWorkflow(false)
    assert.deepEqual(
      stages.map((s) => s.id),
      [
        'analyzing_requirements',
        'identifying_artifacts',
        'generating_brief',
        'preparing_results',
      ],
    )

    let state = createRunningAnalysisProgress({ includeDocumentUploadStages: false })
    assert.equal(state.status, 'running')
    assert.equal(state.activeStageId, 'analyzing_requirements')
    assert.equal(state.uploadDetail, null)
    assert.equal(getAnalysisStageLabel(state.activeStageId), 'Analyzing client requirements')

    state = advancePipelineStageByElapsed(state, 4)
    assert.equal(state.activeStageId, 'identifying_artifacts')
    assert.deepEqual(state.completedStages, ['analyzing_requirements'])

    state = advancePipelineStageByElapsed(state, 9)
    assert.equal(state.activeStageId, 'generating_brief')
    assert.deepEqual(state.completedStages, [
      'analyzing_requirements',
      'identifying_artifacts',
    ])

    // Even at long elapsed durations before HTTP response finishes, preparing_results stays running, never done prematurely
    state = advancePipelineStageByElapsed(state, 25)
    assert.equal(state.activeStageId, 'preparing_results')
    assert.equal(state.completedStages.includes('preparing_results'), false)
    assert.equal(state.status, 'running')
    assert.equal(state.elapsedSeconds, 25)

    // Completion marks all stages done cleanly and clears active stage
    const done = completeAnalysisProgress(state)
    assert.equal(done.status, 'completed')
    assert.equal(done.activeStageId, null)
    assert.deepEqual(
      done.completedStages,
      stages.map((s) => s.id),
    )
  })

  it('tracks real upload progress, extraction transition, and full 6-stage pipeline with documents', () => {
    const stages = getAnalysisStagesForWorkflow(true)
    assert.deepEqual(
      stages.map((s) => s.id),
      [
        'uploading_documents',
        'extracting_documents',
        'analyzing_requirements',
        'identifying_artifacts',
        'generating_brief',
        'preparing_results',
      ],
    )

    let state = createRunningAnalysisProgress({
      includeDocumentUploadStages: true,
      firstFilename: 'requirements.pdf',
      totalFiles: 2,
    })
    assert.equal(state.activeStageId, 'uploading_documents')
    assert.equal(state.uploadDetail?.bytePercent, 0)

    state = applyDocumentUploadProgress(state, {
      currentIndex: 1,
      totalFiles: 2,
      filename: 'requirements.pdf',
      bytePercent: 64,
    })
    assert.equal(state.activeStageId, 'uploading_documents')
    assert.equal(state.uploadDetail?.bytePercent, 64)

    // Reaching 100% uploaded switches honestly to backend extraction without fake byte percentage
    state = applyDocumentUploadProgress(state, {
      currentIndex: 1,
      totalFiles: 2,
      filename: 'requirements.pdf',
      bytePercent: 100,
    })
    assert.equal(state.activeStageId, 'extracting_documents')
    assert.equal(state.uploadDetail?.bytePercent, null)
    assert.deepEqual(state.completedStages, ['uploading_documents'])

    // Transition to second DOCX file upload resets back to uploading_documents with real %
    state = applyDocumentUploadProgress(state, {
      currentIndex: 2,
      totalFiles: 2,
      filename: 'scope.docx',
      bytePercent: 30,
    })
    assert.equal(state.activeStageId, 'uploading_documents')
    assert.equal(state.uploadDetail?.currentIndex, 2)
    assert.equal(state.uploadDetail?.bytePercent, 30)

    // Entering AI generation marks both document stages done
    state = beginPipelineAnalysisStage(state)
    assert.equal(state.activeStageId, 'analyzing_requirements')
    assert.deepEqual(state.completedStages, ['uploading_documents', 'extracting_documents'])
    assert.equal(state.uploadDetail, null)

    const completed = completeAnalysisProgress(state)
    assert.equal(completed.status, 'completed')
    assert.equal(completed.completedStages.length, 6)
  })

  it('handles failures, preserves stage diagnostics, formats timeouts/network errors, and resets cleanly on retry', () => {
    let state = createRunningAnalysisProgress({ includeDocumentUploadStages: false })
    state = advancePipelineStageByElapsed(state, 8)

    const timeoutMsg = formatAnalysisFailureMessage(
      new BriefReadyApiError({
        status: 504,
        code: 'AI_PROVIDER_TIMEOUT',
        message: 'Timed out',
      }),
    )
    assert.match(timeoutMsg, /timed out/i)

    const networkMsg = formatAnalysisFailureMessage(
      new BriefReadyApiError({
        status: 0,
        code: 'NETWORK_ERROR',
        message: 'Network request failed',
      }),
    )
    assert.match(networkMsg, /Network request failed/i)

    const failed = failAnalysisProgress(state, timeoutMsg)
    assert.equal(failed.status, 'failed')
    assert.equal(failed.activeStageId, 'generating_brief')
    assert.equal(failed.errorMessage, timeoutMsg)
    assert.deepEqual(failed.completedStages, [
      'analyzing_requirements',
      'identifying_artifacts',
    ])

    // Subsequent elapsed tick never advances after failure or completion
    assert.deepEqual(advancePipelineStageByElapsed(failed, 99), failed)

    // Retrying or dismissing resets cleanly to fresh state
    const retried = createRunningAnalysisProgress({ includeDocumentUploadStages: false })
    assert.equal(retried.status, 'running')
    assert.equal(retried.errorMessage, null)
    assert.equal(retried.elapsedSeconds, 0)
    assert.deepEqual(retried.completedStages, [])

    const idle = createIdleAnalysisProgress()
    assert.equal(idle.status, 'idle')
    assert.equal(idle.activeStageId, null)
  })
})
