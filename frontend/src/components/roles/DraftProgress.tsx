import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api, type DraftStatus, type Room } from '../../api'
import type { RoomSignal } from '../../roomRealtime'

type Progress = { status: DraftStatus | null; error: string; refresh: () => Promise<void> }
export const DraftProgressContext = createContext<Progress | null>(null)
export function useDraftProgress(room: Room, userId: string, subscribe: (callback: (signal: RoomSignal) => void) => () => void, onRefresh: () => void): Progress {
  const [state, setState] = useState<{status: DraftStatus | null; error: string}>({status:null,error:''})
  const refreshRef = useRef<() => Promise<void>>(async () => {})
  const changed = useRef(onRefresh); changed.current = onRefresh
  useEffect(() => {
    let active = true, fetching = false, again = false
    let previous: DraftStatus | null = null
    setState({status:null,error:''})
    async function refresh() {
      if (fetching) { again = true; return }
      fetching = true
      try {
        const status = await api<DraftStatus>(`/api/rooms/${room.id}/roles/draft/status`)
        if (!active) return
        setState({status,error:''})
        if (previous && (previous.completed !== status.completed || previous.status !== status.status)) changed.current()
        previous = status
      } catch (cause) {
        if (active) setState({status:null,error:cause instanceof Error ? cause.message : 'Không tải được lượt chọn.'})
      } finally {
        fetching = false
        if (active && again) { again = false; await refresh() }
      }
    }
    refreshRef.current = refresh
    if (room.status === 'drafting') void refresh()
    const timer = room.status === 'drafting' ? window.setInterval(() => void refresh(), 8000) : null
    return () => { active = false; if (timer !== null) window.clearInterval(timer); refreshRef.current = async () => {} }
  }, [room.id, userId, room.status])
  const refresh = useCallback(() => refreshRef.current(), [])
  useEffect(() => {
    if (room.status === 'drafting') void refresh()
  }, [room.version, room.status, refresh])
  useEffect(() => subscribe(signal => {
    if (room.status === 'drafting' && (signal.resync || signal.scopes.includes('roles'))) void refresh()
  }), [subscribe, room.status, refresh])
  return { ...state, refresh }
}
export function useRoomDraftProgress(): Progress {
  const progress = useContext(DraftProgressContext)
  if (!progress) throw new Error('Role selection requires the room draft provider')
  return progress
}
