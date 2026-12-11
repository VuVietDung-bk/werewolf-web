/** Serialize guest creation/logout across same-origin tabs when Web Locks exists.
 * The API still verifies every session and enforces one active room per identity.
 */
export async function withGuestSessionLock<T>(action: () => Promise<T>): Promise<T> {
  return navigator.locks?.request
    ? await navigator.locks.request('ma-soi-guest-session', action)
    : await action()
}
