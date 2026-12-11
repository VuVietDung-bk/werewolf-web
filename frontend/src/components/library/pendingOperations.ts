import { api } from '../../api'
import { readDraft, writeDraft } from '../chat/drafts'
export type ImportBody = {
  name: string
  target_id: string | null
  expected_revision: number | null
  client_request_id: string
}
export type PendingImport = { stage_id: string; body: ImportBody }
export type PendingRoom = {
  kind: 'apply' | 'save'
  body: Record<string, unknown> & { client_request_id: string }
}
export type OperationStatus = {
  operation: string
  result: { id?: string; revision?: number; applied?: boolean; deleted?: boolean }
}
const uuid = (value: unknown): value is string =>
  typeof value === 'string' && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value)
export function loadPendingImport(key: string): PendingImport | null {
  try {
    const v = JSON.parse(readDraft(key))
    return v &&
      uuid(v.stage_id) &&
      v.body &&
      uuid(v.body.client_request_id) &&
      typeof v.body.name === 'string' &&
      (v.body.target_id === null || uuid(v.body.target_id)) &&
      (v.body.expected_revision === null || Number.isInteger(v.body.expected_revision))
      ? v
      : null
  } catch {
    return null
  }
}
export function loadPendingRoom(key: string): PendingRoom | null {
  try {
    const v = JSON.parse(readDraft(key))
    return v && ['apply', 'save'].includes(v.kind) && v.body && uuid(v.body.client_request_id)
      ? v
      : null
  } catch {
    return null
  }
}
export const storePending = (key: string, value: PendingImport | PendingRoom | null) =>
  writeDraft(key, value ? JSON.stringify(value) : '')
export const operationStatus = (id: string) =>
  api<OperationStatus>('/api/role-library/operations/' + encodeURIComponent(id))
