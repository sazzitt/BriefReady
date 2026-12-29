import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { isWorkspacePathname, shouldShowLandingPage } from '../src/lib/landing-helpers.ts'

describe('landing page visibility helpers', () => {
  it('detects direct workspace pathnames accurately', () => {
    assert.equal(isWorkspacePathname('/app'), true)
    assert.equal(isWorkspacePathname('/app/'), true)
    assert.equal(isWorkspacePathname('/workspace'), true)
    assert.equal(isWorkspacePathname('/'), false)
    assert.equal(isWorkspacePathname('/review'), false)
  })

  it('shows landing page only for unauthenticated visitors without drafts or direct workspace entry', () => {
    assert.equal(
      shouldShowLandingPage({
        authStatus: 'unauthenticated',
        hasStoredAnonToken: false,
        hasEnteredWorkspace: false,
        pathname: '/',
      }),
      true,
    )

    assert.equal(
      shouldShowLandingPage({
        authStatus: 'unconfigured',
        hasStoredAnonToken: false,
        hasEnteredWorkspace: false,
        pathname: '/',
      }),
      true,
    )

    assert.equal(
      shouldShowLandingPage({
        authStatus: 'loading',
        hasStoredAnonToken: false,
        hasEnteredWorkspace: false,
        pathname: '/',
      }),
      false,
    )

    assert.equal(
      shouldShowLandingPage({
        authStatus: 'authenticated',
        hasStoredAnonToken: false,
        hasEnteredWorkspace: false,
        pathname: '/',
      }),
      false,
    )

    assert.equal(
      shouldShowLandingPage({
        authStatus: 'unauthenticated',
        hasStoredAnonToken: true,
        hasEnteredWorkspace: false,
        pathname: '/',
      }),
      false,
    )

    assert.equal(
      shouldShowLandingPage({
        authStatus: 'unauthenticated',
        hasStoredAnonToken: false,
        hasEnteredWorkspace: true,
        pathname: '/',
      }),
      false,
    )

    assert.equal(
      shouldShowLandingPage({
        authStatus: 'unauthenticated',
        hasStoredAnonToken: false,
        hasEnteredWorkspace: false,
        pathname: '/app',
      }),
      false,
    )
  })
})
