import { useState } from 'react'
import type { Role } from '../../api'
export type ComparableRole = Omit<Role, 'id'> & { id?: string; key?: string; asset_key?: string }
const fields: [string, string][] = [
  ['name', 'Tên'],
  ['description', 'Mô tả'],
  ['faction_label', 'Phe'],
  ['seer_result', 'Tiên tri soi ra'],
  ['team_chat_label', 'Đội chat'],
  ['quantity', 'Số bản'],
  ['role_kind', 'Loại role'],
  ['request_phases', 'Pha yêu cầu'],
  ['request_when_dead', 'Yêu cầu khi chết'],
  ['host_contact.can_initiate', 'Tự mở chat quản trò'],
  ['host_contact.initiate_phases', 'Pha mở chat'],
  ['host_contact.reply_allowed', 'Được trả lời khi được hỏi'],
  ['host_contact.when_dead', 'Liên hệ quản trò khi chết'],
  ['icon_key', 'Icon mẫu'],
  ['icon_id', 'Ảnh riêng'],
]
const nameKey = (name: string) => name.normalize('NFC').trim().toLocaleLowerCase('vi')
function value(role: ComparableRole, path: string): unknown {
  return path
    .split('.')
    .reduce<unknown>(
      (item, key) =>
        item && typeof item === 'object' ? (item as Record<string, unknown>)[key] : undefined,
      role,
    )
}
function comparable(item: unknown) {
  return Array.isArray(item)
    ? [...item].sort()
    : typeof item === 'string'
      ? item.normalize('NFC').trim()
      : (item ?? null)
}
function display(item: unknown, path: string) {
  if (path === 'icon_id') return item ? 'Có ảnh riêng' : 'Không có ảnh riêng'
  if (typeof item === 'boolean') return item ? 'Có' : 'Không'
  if (Array.isArray(item))
    return (
      item.map((p) => (p === 'day' ? 'Ngày' : p === 'night' ? 'Đêm' : String(p))).join(', ') ||
      'Không'
    )
  if (path === 'role_kind') return item === 'active' ? 'Chủ động' : 'Bị động'
  return item === null || item === undefined || item === '' ? 'Không' : String(item)
}
export function compareRoles(
  before: ComparableRole[],
  after: ComparableRole[],
  by: 'key' | 'name',
  mode: 'replace' | 'add' = 'replace',
) {
  const identify = (role: ComparableRole) =>
    by === 'key' ? (role.key ?? role.id ?? nameKey(role.name)) : nameKey(role.name)
  const old = new Map(before.map((role) => [identify(role), role])),
    next = new Map(after.map((role) => [identify(role), role]))
  const added = after.filter((role) => mode === 'add' || !old.has(identify(role)))
  const removed = mode === 'add' ? [] : before.filter((role) => !next.has(identify(role)))
  const changed =
    mode === 'add'
      ? []
      : after.flatMap((role) => {
          const prior = old.get(identify(role))
          if (!prior) return []
          const changes = fields
            .filter(
              ([path]) =>
                JSON.stringify(comparable(value(prior, path))) !==
                JSON.stringify(comparable(value(role, path))),
            )
            .map(([path, label]) => ({
              path,
              label,
              before: display(value(prior, path), path),
              after: display(value(role, path), path),
            }))
          // File preview has an asset reference rather than an internal icon UUID.
          if (
            role.asset_key &&
            prior.icon_key === 'upload' &&
            !changes.some((c) => c.path === 'icon_id')
          )
            changes.push({
              path: 'icon_id',
              label: 'Ảnh riêng',
              before: 'Ảnh đang dùng',
              after: 'Ảnh từ file nhập',
            })
          return changes.length ? [{ role, changes }] : []
        })
  return {
    added,
    removed,
    changed,
    same: mode === 'add' ? before.length : after.length - added.length - changed.length,
  }
}
function Change({ item }: { item: ReturnType<typeof compareRoles>['changed'][number] }) {
  const [open, setOpen] = useState(false)
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        {item.role.name} · {item.changes.map((change) => change.label).join(', ')}
      </summary>
      {open && (
        <dl className="rla-diff-fields">
          {item.changes.map((change) => (
            <div key={change.path}>
              <dt>{change.label}</dt>
              <dd>
                <span>Trước</span>
                <p>{change.before}</p>
                <span>Sau</span>
                <p>{change.after}</p>
              </dd>
            </div>
          ))}
        </dl>
      )}
    </details>
  )
}
export default function RoleDiff({
  before,
  after,
  by = 'name',
  mode = 'replace',
}: {
  before: ComparableRole[]
  after: ComparableRole[]
  by?: 'key' | 'name'
  mode?: 'replace' | 'add'
}) {
  const result = compareRoles(before, after, by, mode)
  return (
    <section className="rla-diff" aria-label="So sánh cấu hình role">
      <p>
        Thêm {result.added.length} · sửa {result.changed.length} · bỏ {result.removed.length} · cấu
        hình giống nhau {result.same}.
      </p>
      {!!result.added.length && (
        <details>
          <summary>Role được thêm ({result.added.length})</summary>
          <p>{result.added.map((role) => role.name).join(', ')}</p>
        </details>
      )}
      {!!result.removed.length && (
        <details>
          <summary>Role bị bỏ ({result.removed.length})</summary>
          <p>{result.removed.map((role) => role.name).join(', ')}</p>
        </details>
      )}
      {result.changed.map((item) => (
        <Change key={item.role.key ?? item.role.id ?? item.role.name} item={item} />
      ))}
      {result.changed.some((item) => item.changes.some((c) => c.path === 'icon_id')) && (
        <p className="muted small">
          Ảnh riêng theo nguồn đã chọn; hệ thống có thể tái sử dụng ảnh giống nhau.
        </p>
      )}
    </section>
  )
}
