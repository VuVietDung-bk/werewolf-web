import type { Role } from '../../api'
import { ROLE_ICONS } from '../../roleIconRegistry'
import { draftKey, readDraft, writeDraft } from '../chat/drafts'

export type RoleDraft = Omit<Role, 'id'>
export const blankRole: RoleDraft = {
  name: '', description: '', faction_label: 'Làng', seer_result: '', team_chat_label: null, quantity: 0,
  role_kind: 'passive', request_phases: [], request_when_dead: false,
  host_contact: { can_initiate: false, initiate_phases: [], reply_allowed: true, when_dead: false },
  icon_key: 'auto', icon_id: null,
}
export const roleDraftKey = (host: string, room: string, id: string) => draftKey(host, room, `role-editor:${id}`)
export function loadRoleDraft(key: string): RoleDraft | null {
  try {
    const item = JSON.parse(readDraft(key)) as RoleDraft
    const phases = (value: unknown): value is Role['request_phases'] => Array.isArray(value) && value.every(p => p === 'day' || p === 'night')
    if (!item || !['name', 'description', 'faction_label', 'seer_result'].every(field => typeof item[field as keyof RoleDraft] === 'string') ||
      !(item.team_chat_label === null || typeof item.team_chat_label === 'string') ||
      !Number.isInteger(item.quantity) || item.quantity < 0 || item.quantity > 30 ||
      !['active', 'passive'].includes(item.role_kind) || !phases(item.request_phases) || typeof item.request_when_dead !== 'boolean' ||
      !item.host_contact || !['can_initiate', 'reply_allowed', 'when_dead'].every(field => typeof item.host_contact[field as keyof Role['host_contact']] === 'boolean') ||
      !phases(item.host_contact.initiate_phases) || !(item.icon_key==='upload'||Object.hasOwn(ROLE_ICONS,item.icon_key)) ||
      !(item.icon_id === null || typeof item.icon_id === 'string')) return null
    return item
  } catch { return null }
}
export const storeRoleDraft = (key: string, draft: RoleDraft | null) => writeDraft(key, draft ? JSON.stringify(draft) : '')
