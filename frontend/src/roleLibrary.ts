import type { Role } from './api'
import { builtinIconUrl, resolvedIconKey } from './roleIcons'
export type LibraryRole = Omit<Role, 'id'> & { key: string }
export type LibraryDocument = {
  name: string
  description: string
  roles: LibraryRole[]
  distribution_preferences: { mode: 'random' | 'draft'; candidate_keys: string[] }
}
export type RoleSource = { kind: 'builtin' | 'saved'; id: string; revision: string }
export type LibraryDetail = { id: string; revision: number | string; document: LibraryDocument }
export type LibraryMeta = {
  id: string
  revision: number | string
  name: string
  description: string
  role_count: number
  total_quantity?: number
  updated_at?: string
}
export const libraryIcon = (role: Pick<Role, 'icon_key' | 'icon_id' | 'name' | 'faction_label'>) =>
  role.icon_key === 'upload' && role.icon_id
    ? `/api/role-library/icons/${role.icon_id}`
    : builtinIconUrl(resolvedIconKey(role))
export const blankDocument = (): LibraryDocument => ({
  name: 'Bộ role mới',
  description: '',
  roles: [],
  distribution_preferences: { mode: 'random', candidate_keys: [] },
})
export const editorRoles = (doc: LibraryDocument): Role[] =>
  doc.roles.map(({ key, ...role }) => ({ ...role, id: key }))
export function localDocument(value: unknown): value is LibraryDocument {
  if (!value || typeof value !== 'object') return false
  const v = value as LibraryDocument
  return (
    typeof v.name === 'string' &&
    typeof v.description === 'string' &&
    Array.isArray(v.roles) &&
    v.roles.length <= 100 &&
    v.roles.every((r) => typeof r.key === 'string' && typeof r.name === 'string') &&
    !!v.distribution_preferences &&
    Array.isArray(v.distribution_preferences.candidate_keys)
  )
}
