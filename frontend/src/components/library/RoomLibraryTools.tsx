import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, ApiError, jsonBody, type Identity, type RoleCatalog, type Room } from '../../api'
import type { LibraryDetail, RoleSource } from '../../roleLibrary'
import { limitName } from '../../nameLimits'
import { useRequestIds, acknowledgeRequestId } from '../../useRequestIds'
import { draftKey } from '../chat/drafts'
import LibraryPicker from './LibraryPicker'
import LibraryDialog from './LibraryDialog'
import ImportDialog from './ImportDialog'
import RoleDiff from './RoleDiff'
import {
  loadPendingRoom,
  storePending,
  operationStatus,
  type PendingRoom,
} from './pendingOperations'

type Selection = { source: RoleSource; detail: LibraryDetail; target: RoleCatalog }
export default function RoomLibraryTools({
  room,
  catalog,
  onChanged,
}: {
  room: Room
  catalog: RoleCatalog
  onChanged: () => Promise<void>
}) {
  const identity: Identity = { id: room.host_id, display_name: 'Quản trò' },
    cacheKey = draftKey(room.host_id, room.id, 'library-operation')
  const [picker, setPicker] = useState(false),
    [sourceFilter, setSourceFilter] = useState(''),
    [selected, setSelected] = useState<Selection | null>(null),
    [mode, setMode] = useState<'replace' | 'add'>('replace'),
    [keys, setKeys] = useState<string[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [notice, setNotice] = useState(''),
    [saveBase, setSaveBase] = useState<RoleCatalog | null>(null),
    [name, setName] = useState(limitName(catalog.name, 40)),
    [importing, setImporting] = useState(false),
    [pending, setPending] = useState<PendingRoom | null>(() => loadPendingRoom(cacheKey))
  const requestId = useRequestIds(),
    mounted = useRef(false)
  useLayoutEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  function clearOperation(operation: PendingRoom) {
    storePending(cacheKey, null)
    acknowledgeRequestId(operation.body.client_request_id)
    setPending(null)
  }
  function success(kind: PendingRoom['kind']) {
    setSelected(null)
    setSaveBase(null)
    setNotice(
      kind === 'apply'
        ? 'Đã sao chép bộ role vào phòng.'
        : 'Đã lưu bộ cấu hình vào thư viện cá nhân.',
    )
  }
  useEffect(() => {
    const operation = loadPendingRoom(cacheKey)
    if (!operation) return
    let live = true
    setBusy(true)
    void operationStatus(operation.body.client_request_id)
      .then(async (status) => {
        if (!live || !mounted.current) return
        if (status.operation !== 'room-' + operation.kind)
          throw new Error('Xác nhận không khớp lệnh đang chờ.')
        clearOperation(operation)
        success(operation.kind)
        if (operation.kind === 'apply') await onChanged()
      })
      .catch((cause) => {
        if (live && mounted.current)
          setError(
            cause instanceof ApiError && cause.status === 404
              ? 'Chưa có xác nhận lệnh trước. Có thể kiểm tra hoặc thử lại đúng lệnh đã gửi.'
              : cause.message,
          )
      })
      .finally(() => {
        if (live && mounted.current) setBusy(false)
      })
    return () => {
      live = false
    }
  }, [cacheKey])
  async function checkPending() {
    if (!pending || busy) return
    setBusy(true)
    setError('')
    try {
      const result = await operationStatus(pending.body.client_request_id)
      if (result.operation !== 'room-' + pending.kind)
        throw new Error('Xác nhận không khớp lệnh đang chờ.')
      if (!mounted.current) return
      clearOperation(pending)
      success(pending.kind)
      if (pending.kind === 'apply') await onChanged()
    } catch (cause) {
      if (!mounted.current) return
      setError(
        cause instanceof ApiError && cause.status === 404
          ? 'Chưa có xác nhận; thử lại đúng lệnh cũ vẫn dùng cùng mã thao tác.'
          : (cause as Error).message,
      )
    } finally {
      if (mounted.current) setBusy(false)
    }
  }
  async function submit(operation: PendingRoom) {
    if (busy) return
    setBusy(true)
    setError('')
    setPending(operation)
    storePending(cacheKey, operation)
    try {
      await api(`/api/rooms/${room.id}/role-library/${operation.kind}`, {
        method: 'POST',
        body: jsonBody(operation.body),
      })
      if (!mounted.current) return
      clearOperation(operation)
      success(operation.kind)
      if (operation.kind === 'apply') await onChanged()
    } catch (cause) {
      if (!mounted.current) return
      if (cause instanceof ApiError && cause.status < 500 && cause.status !== 429)
        clearOperation(operation)
      setError((cause as Error).message)
    } finally {
      if (mounted.current) setBusy(false)
    }
  }
  async function apply() {
    if (pending) {
      await submit(pending)
      return
    }
    if (!selected) return
    const payload = {
      source: selected.source,
      mode,
      selected_keys: keys,
      expected_catalog_version: selected.target.catalog_version,
    }
    const command = requestId({ owner: room.host_id, room: room.id, apply: payload })
    await submit({ kind: 'apply', body: { ...payload, client_request_id: command.id } })
  }
  async function saveRoom() {
    if (pending) {
      await submit(pending)
      return
    }
    if (!saveBase) return
    const payload = {
      name: name.trim(),
      description: '',
      expected_catalog_version: saveBase.catalog_version,
    }
    const command = requestId({ owner: room.host_id, room: room.id, saveLibrary: payload })
    await submit({ kind: 'save', body: { ...payload, client_request_id: command.id } })
  }
  function select(source: RoleSource, detail: LibraryDetail) {
    setSelected({ source, detail, target: catalog })
    setSourceFilter('')
    setKeys(detail.document.roles.map((role) => role.key))
    setMode('replace')
    setError('')
    setPicker(false)
  }
  const chosen = selected?.detail.document.roles.filter((role) => keys.includes(role.key)) ?? [],
    base = selected?.target ?? catalog,
    stale = !!selected && base.catalog_version !== catalog.catalog_version,
    saveStale = !!saveBase && saveBase.catalog_version !== catalog.catalog_version
  const collisions =
    mode === 'add'
      ? chosen.filter((role) =>
          base.roles.some(
            (old) =>
              old.name.normalize('NFC').toLocaleLowerCase('vi') ===
              role.name.toLocaleLowerCase('vi'),
          ),
        )
      : []
  return (
    <>
      <div className="rla-tools">
        <button type="button" disabled={busy || !!pending} onClick={() => setPicker(true)}>
          Nạp bộ role…
        </button>
        <button type="button" disabled={busy || !!pending} onClick={() => setImporting(true)}>
          Nhập bộ từ file…
        </button>
        <button
          type="button"
          disabled={busy || !!pending}
          onClick={() => {
            setName(limitName(catalog.name, 40))
            setSaveBase(catalog)
            setError('')
          }}
        >
          Lưu bộ về thư viện…
        </button>
      </div>
      {pending && (
        <div className="rla-status" role="status">
          Lệnh {pending.kind === 'apply' ? 'nạp' : 'lưu'} bộ đang chờ xác nhận.{' '}
          <button type="button" disabled={busy} onClick={() => void checkPending()}>
            Kiểm tra thao tác đã gửi
          </button>
          <button type="button" disabled={busy} onClick={() => void submit(pending)}>
            Thử lại lệnh đã gửi
          </button>
        </div>
      )}
      {notice && <p role="status">{notice}</p>}
      {!selected && !saveBase && error && <p role="alert">{error}</p>}
      {picker && (
        <LibraryPicker identity={identity} onClose={() => setPicker(false)} onPick={select} />
      )}
      {selected && (
        <LibraryDialog
          title="Áp dụng bộ role vào phòng"
          busy={busy}
          onClose={() => setSelected(null)}
          footer={
            <button
              type="button"
              disabled={
                busy ||
                (!pending &&
                  (stale ||
                    !!collisions.length ||
                    chosen.length + (mode === 'add' ? base.roles.length : 0) > 100))
              }
              onClick={() => void apply()}
            >
              {pending ? 'Thử lại lệnh đã gửi' : 'Xác nhận áp dụng'}
            </button>
          }
        >
          <p>
            Nguồn: {selected.detail.document.name} · bản {selected.source.revision}. Danh mục đích:
            bản {base.catalog_version}.
          </p>
          {stale && (
            <p role="alert">
              Bộ phòng đã thay đổi sang bản {catalog.catalog_version}. Cần xem lại khác biệt trước
              khi áp dụng.{' '}
              {!pending && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setSelected({ ...selected, target: catalog })
                    setError('')
                  }}
                >
                  Xem lại khác biệt
                </button>
              )}
            </p>
          )}
          <label htmlFor="rla-apply-mode">Cách nạp</label>
          <select
            id="rla-apply-mode"
            disabled={busy || !!pending}
            value={mode}
            onChange={(e) => setMode(e.target.value as 'replace' | 'add')}
          >
            <option value="replace">Thay toàn bộ bộ hiện tại</option>
            <option value="add">Thêm các role được chọn</option>
          </select>
          <p>
            {mode === 'replace'
              ? `Bỏ ${base.roles.length} định nghĩa cũ, thêm ${chosen.length} định nghĩa mới`
              : `Giữ ${base.roles.length} định nghĩa và thêm ${chosen.length}`}{' '}
            · tổng{' '}
            {chosen.reduce((n, role) => n + role.quantity, 0) +
              (mode === 'add' ? base.roles.reduce((n, role) => n + role.quantity, 0) : 0)}{' '}
            bản. Phân role vẫn do bạn bắt đầu sau.
          </p>
          <RoleDiff before={base.roles} after={chosen} by="name" mode={mode} />
          <p>
            {mode === 'replace'
              ? `Tên bộ: ${base.name} → ${selected.detail.document.name}. Cách phát: ${base.distribution_preferences?.mode ?? 'random'} → ${selected.detail.document.distribution_preferences.mode}; kho ứng viên mới có ${selected.detail.document.distribution_preferences.candidate_keys.filter((key) => keys.includes(key)).length} role.`
              : 'Tên bộ và cách phát hiện tại được giữ.'}
          </p>
          <div className="rla-tools">
            <label>
              Tìm role trong bộ nguồn
              <input
                disabled={busy || !!pending}
                value={sourceFilter}
                onChange={(event) => setSourceFilter(event.target.value)}
              />
            </label>
            <button
              type="button"
              disabled={busy || !!pending}
              onClick={() => setKeys(selected.detail.document.roles.map((role) => role.key))}
            >
              Chọn tất cả
            </button>
            <button type="button" disabled={busy || !!pending} onClick={() => setKeys([])}>
              Bỏ chọn tất cả
            </button>
          </div>
          <div className="rla-preview">
            {selected.detail.document.roles
              .filter((role) =>
                role.name
                  .normalize('NFD')
                  .replace(/[\u0300-\u036f]/g, '')
                  .replace(/đ/gi, 'd')
                  .toLowerCase()
                  .includes(
                    sourceFilter
                      .normalize('NFD')
                      .replace(/[\u0300-\u036f]/g, '')
                      .replace(/đ/gi, 'd')
                      .toLowerCase(),
                  ),
              )
              .map((role) => (
                <details key={role.key}>
                  <summary>
                    <input
                      aria-label={`Nạp ${role.name}`}
                      type="checkbox"
                      disabled={busy || !!pending}
                      checked={keys.includes(role.key)}
                      onChange={(e) =>
                        setKeys((old) =>
                          e.target.checked
                            ? [...old, role.key]
                            : old.filter((key) => key !== role.key),
                        )
                      }
                    />
                    {role.name} · {role.quantity} bản · {role.faction_label}
                  </summary>
                  <p>{role.description}</p>
                  <p>
                    Yêu cầu: {role.request_phases.join(', ') || 'bị động'}; soi ra:{' '}
                    {role.seer_result}; đội chat: {role.team_chat_label ?? 'không'}.
                  </p>
                </details>
              ))}
          </div>
          {!!collisions.length && (
            <p role="alert">
              Tên trùng: {collisions.map((role) => role.name).join(', ')}. Bỏ chọn hoặc dùng thay
              toàn bộ; không cộng số bản ngầm.
            </p>
          )}
          {error && <p role="alert">{error}</p>}
        </LibraryDialog>
      )}
      {saveBase && (
        <LibraryDialog
          title="Lưu bộ cấu hình phòng"
          busy={busy}
          onClose={() => setSaveBase(null)}
          footer={
            <button
              type="button"
              disabled={busy || (!pending && (!name.trim() || saveStale))}
              onClick={() => void saveRoom()}
            >
              {pending ? 'Thử lại lệnh đã gửi' : 'Lưu thành bộ mới'}
            </button>
          }
        >
          <label>
            Tên bộ role
            <input
              disabled={busy || !!pending}
              maxLength={80}
              value={name}
              onChange={(e) => setName(limitName(e.target.value, 40))}
            />
          </label>
          <p>
            Bản danh mục {saveBase.catalog_version} · {saveBase.roles.length} role ·{' '}
            {saveBase.roles.reduce((n, role) => n + role.quantity, 0)} bản.
          </p>
          <p>
            Chỉ lưu định nghĩa, số bản, icon và cách phát đã lưu; không chứa danh tính, phân vai,
            chat, ghi chú hoặc diễn biến.
          </p>
          {saveStale && (
            <p role="alert">
              Bộ phòng vừa thay đổi.{' '}
              {!pending && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setSaveBase(catalog)
                    setError('')
                  }}
                >
                  Xem lại cấu hình mới
                </button>
              )}
            </p>
          )}
          {error && <p role="alert">{error}</p>}
        </LibraryDialog>
      )}
      {importing && (
        <ImportDialog
          identity={identity}
          ensureGuest={() => api('/api/auth/me')}
          onClose={() => setImporting(false)}
          onSaved={(detail) => {
            setImporting(false)
            select({ kind: 'saved', id: detail.id, revision: String(detail.revision) }, detail)
          }}
        />
      )}
    </>
  )
}
