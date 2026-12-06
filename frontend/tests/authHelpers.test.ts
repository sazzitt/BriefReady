import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  ANONYMOUS_CLAIM_TOKEN_STORAGE_KEY,
  clearStoredClaimToken,
  getStoredClaimToken,
  setStoredClaimToken,
  type KeyValueStorage,
} from '../src/lib/claim-token.ts'
import { resolveFrontendEnv } from '../src/lib/env.ts'
import {
  createSupabaseBrowserClient,
  isSessionExpiringSoon,
  resolveValidAccessToken,
} from '../src/lib/supabase.ts'

function createMemoryStorage(): KeyValueStorage {
  const map = new Map<string, string>()
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value)
    },
    removeItem: (key) => {
      map.delete(key)
    },
  }
}

describe('frontend env, claim token storage, and Supabase session helpers', () => {
  it('resolves public Supabase and API env configuration safely', () => {
    const unconfigured = resolveFrontendEnv({})
    assert.equal(unconfigured.apiBaseUrl, 'http://127.0.0.1:8000')
    assert.equal(unconfigured.supabaseUrl, null)
    assert.equal(unconfigured.supabaseAnonKey, null)
    assert.equal(unconfigured.isSupabaseAuthConfigured, false)
    assert.equal(createSupabaseBrowserClient(unconfigured), null)

    const configured = resolveFrontendEnv({
      VITE_API_BASE_URL: 'https://api.example.com///',
      VITE_SUPABASE_URL: 'https://demo.supabase.co/',
      VITE_SUPABASE_ANON_KEY: '  public-anon-key  ',
    })
    assert.equal(configured.apiBaseUrl, 'https://api.example.com')
    assert.equal(configured.supabaseUrl, 'https://demo.supabase.co')
    assert.equal(configured.supabaseAnonKey, 'public-anon-key')
    assert.equal(configured.isSupabaseAuthConfigured, true)
  })

  it('stores, reads, trims, and clears anonymous claim tokens', () => {
    const storage = createMemoryStorage()
    assert.equal(getStoredClaimToken(storage), null)

    setStoredClaimToken('  claim-abc-123  ', storage)
    assert.equal(storage.getItem(ANONYMOUS_CLAIM_TOKEN_STORAGE_KEY), 'claim-abc-123')
    assert.equal(getStoredClaimToken(storage), 'claim-abc-123')

    clearStoredClaimToken(storage)
    assert.equal(getStoredClaimToken(storage), null)
  })

  it('refreshes expiring Supabase sessions and flags unrecoverable expiry', async () => {
    assert.equal(isSessionExpiringSoon({ expires_at: 1020 }, 1000), true)
    assert.equal(isSessionExpiringSoon({ expires_at: 1120 }, 1000), false)

    let refreshCalled = 0
    const mockSupabaseOk = {
      auth: {
        getSession: async () => ({
          data: { session: { access_token: 'old-jwt', expires_at: 1010 } as never },
          error: null,
        }),
        refreshSession: async () => {
          refreshCalled += 1
          return {
            data: { session: { access_token: 'refreshed-jwt', expires_at: 4600 } as never },
            error: null,
          }
        },
      },
    }

    const token = await resolveValidAccessToken(mockSupabaseOk as never, { nowSeconds: 1000 })
    assert.equal(refreshCalled, 1)
    assert.equal(token, 'refreshed-jwt')

    let expiredNotified = false
    const mockSupabaseFail = {
      auth: {
        getSession: async () => ({
          data: { session: { access_token: 'old-jwt', expires_at: 1005 } as never },
          error: null,
        }),
        refreshSession: async () => ({
          data: { session: null },
          error: { message: 'Refresh token expired' } as never,
        }),
      },
    }

    const failedToken = await resolveValidAccessToken(mockSupabaseFail as never, {
      nowSeconds: 1000,
      onSessionExpired: () => {
        expiredNotified = true
      },
    })
    assert.equal(failedToken, null)
    assert.equal(expiredNotified, true)
  })
})
