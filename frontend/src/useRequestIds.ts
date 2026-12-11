// Compact signatures are local cache keys, not security hashes. The server
// independently verifies the full payload with SHA-256 before any replay.
// Keeping large role documents out of this store preserves IDs across reload
// even when several pending commands have near-1MiB documents.
const STORAGE = 'ma-soi-pending-command-ids:v2',
  LEGACY = 'ma-soi-pending-command-ids:v1'
const pending = new Map<string, string>()
function signature(text: string) {
  let first = 2166136261,
    second = 0x9e3779b9
  for (let index = 0; index < text.length; index++) {
    const value = text.charCodeAt(index)
    first = Math.imul(first ^ value, 16777619)
    second = Math.imul(second ^ value, 2246822519)
  }
  return `${text.length}:${(first >>> 0).toString(16)}:${(second >>> 0).toString(16)}`
}
try {
  const current = sessionStorage.getItem(STORAGE),
    saved = JSON.parse(current ?? sessionStorage.getItem(LEGACY) ?? '[]') as unknown
  if (Array.isArray(saved))
    for (const pair of saved.slice(-32))
      if (Array.isArray(pair) && typeof pair[0] === 'string' && typeof pair[1] === 'string')
        pending.set(current ? pair[0] : signature(pair[0]), pair[1])
} catch {
  /* memory fallback */
}
function persist() {
  while (pending.size > 32) pending.delete(pending.keys().next().value!)
  try {
    sessionStorage.setItem(STORAGE, JSON.stringify([...pending]))
    sessionStorage.removeItem(LEGACY)
  } catch {
    /* memory fallback */
  }
}
export function acknowledgeRequestId(id: string) {
  for (const [key, value] of pending) if (value === id) pending.delete(key)
  persist()
}
export function clearPendingRequests() {
  pending.clear()
  try {
    sessionStorage.removeItem(STORAGE)
    sessionStorage.removeItem(LEGACY)
  } catch {
    /* unavailable */
  }
}
/** Keep one id for retries of the same command until the API confirms it. */
export function useRequestIds() {
  return (command: unknown) => {
    const key = signature(JSON.stringify(command))
    let id = pending.get(key)
    if (!id) {
      id = crypto.randomUUID()
      pending.set(key, id)
      persist()
    }
    return {
      id,
      acknowledge: () => {
        pending.delete(key)
        persist()
      },
    }
  }
}
