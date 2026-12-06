export const ANONYMOUS_CLAIM_TOKEN_STORAGE_KEY = 'briefready.anonymous_claim_token'

export interface KeyValueStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

function resolveDefaultStorage(): KeyValueStorage | null {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      return window.localStorage
    }
  } catch {
    return null
  }
  return null
}

export function getStoredClaimToken(storage: KeyValueStorage | null = resolveDefaultStorage()): string | null {
  if (!storage) {
    return null
  }
  try {
    const raw = storage.getItem(ANONYMOUS_CLAIM_TOKEN_STORAGE_KEY)
    const trimmed = raw?.trim()
    return trimmed ? trimmed : null
  } catch {
    return null
  }
}

export function setStoredClaimToken(
  token: string,
  storage: KeyValueStorage | null = resolveDefaultStorage(),
): void {
  const trimmed = token.trim()
  if (!trimmed || !storage) {
    return
  }
  try {
    storage.setItem(ANONYMOUS_CLAIM_TOKEN_STORAGE_KEY, trimmed)
  } catch {
    // Ignore storage quota or sandbox restrictions gracefully.
  }
}

export function clearStoredClaimToken(
  storage: KeyValueStorage | null = resolveDefaultStorage(),
): void {
  if (!storage) {
    return
  }
  try {
    storage.removeItem(ANONYMOUS_CLAIM_TOKEN_STORAGE_KEY)
  } catch {
    // Ignore storage sandbox errors gracefully.
  }
}
