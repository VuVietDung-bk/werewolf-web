import type { Room } from './api'

export function nextPhaseLabel(room: Pick<Room, 'phase_type' | 'round_number'>): string {
  return room.phase_type === 'day' ? `Đêm ${room.round_number + 1}` : `Ngày ${room.round_number}`
}
