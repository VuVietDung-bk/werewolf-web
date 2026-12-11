import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, ApiError, jsonBody, type Identity } from '../../api'
import type { LibraryDetail, LibraryDocument } from '../../roleLibrary'
import { libraryIcon } from '../../roleLibrary'
import { DISPLAY_NAME_MAX, limitName } from '../../nameLimits'
import { draftKey, readDraft, writeDraft } from '../chat/drafts'
import LibraryDialog from './LibraryDialog'
import LibraryPicker from './LibraryPicker'
import RoleDiff from './RoleDiff'
import {
  loadPendingImport,
  storePending,
  operationStatus,
  type PendingImport,
} from './pendingOperations'
import { useRequestIds, acknowledgeRequestId } from '../../useRequestIds'

type Preview = {
  id: string
  expires_at: string
  document: LibraryDocument
  role_count: number
  icon_count: number
  icon_bytes: number
  thumbnails: Record<string, string>
}
const previewFlights = new Map<string, Promise<Preview>>()
function resumePreview(owner: string, id: string) {
  const key = owner + ':' + id
  let request = previewFlights.get(key)
  if (!request) {
    request = api<Preview>('/api/role-library/imports/' + id)
    previewFlights.set(key, request)
    void request.finally(() => previewFlights.delete(key)).catch(() => {})
  }
  return request
}
export default function ImportDialog({
  identity,
  ensureGuest,
  onSaved,
  onClose,
}: {
  identity: Identity | null
  ensureGuest: (name: string) => Promise<Identity>
  onSaved: (detail: LibraryDetail) => void
  onClose: () => void
}) {
  const [preview, setPreview] = useState<Preview | null>(null),
    [pending, setPending] = useState<PendingImport | null>(null),
    [file, setFile] = useState<File | null>(null),
    [name, setName] = useState(''),
    [guest, setGuest] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [target, setTarget] = useState<LibraryDetail | null>(null),
    [picker, setPicker] = useState(false),
    [confirmed, setConfirmed] = useState(false),
    [resumeEpoch, setResumeEpoch] = useState(0)
  const requestId = useRequestIds(),
    flight = useRef(false),
    owner = identity?.id ?? 'anonymous',
    stageKey = draftKey(owner, 'role-library', 'import-stage'),
    pendingKey = draftKey(owner, 'role-library', 'pending-import')
  const mounted = useRef(false)
  useLayoutEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  function clearOperation(operation: PendingImport) {
    storePending(pendingKey, null)
    writeDraft(stageKey, '')
    acknowledgeRequestId(operation.body.client_request_id)
    setPending(null)
  }
  useEffect(() => {
    const command = loadPendingImport(pendingKey),
      saved = command?.stage_id ?? readDraft(stageKey)
    if (!saved) return
    let live = true
    setBusy(true)
    setError('')
    setPending(command)
    async function recover(): Promise<boolean> {
      if (!command) return false
      let result
      try {
        result = await operationStatus(command.body.client_request_id)
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 404) return false
        throw cause
      }
      if (result.operation !== 'import:' + command.stage_id || !result.result.id)
        throw new Error('Xác nhận không khớp lệnh nhập đang chờ.')
      let detail: LibraryDetail | null = null
      try {
        detail = await api<LibraryDetail>('/api/role-library/sets/' + result.result.id)
      } catch (cause) {
        if (!(cause instanceof ApiError && [404, 410].includes(cause.status))) throw cause
      }
      if (live && mounted.current) {
        clearOperation(command)
        setPreview(null)
        if (detail) onSaved(detail)
        else
          setError(
            'Lệnh nhập đã ghi thành công; bộ đích đã được xóa sau đó. Không cần gửi lại lệnh cũ.',
          )
      }
      return true
    }
    async function restore() {
      if (await recover()) return
      let value: Preview
      try {
        value = await resumePreview(owner, saved)
      } catch (cause) {
        if (cause instanceof ApiError && [404, 410].includes(cause.status)) {
          // Receipt and stage deletion commit atomically. Re-read the receipt after
          // a missing stage before concluding that no write was recorded.
          if (await recover()) return
          if (live && mounted.current) {
            if (command) clearOperation(command)
            writeDraft(stageKey, '')
            setPreview(null)
          }
        }
        throw cause
      }
      let previous: LibraryDetail | null = null
      if (command?.body.target_id) {
        try {
          previous = await api<LibraryDetail>(
            `/api/role-library/sets/${command.body.target_id}?revision=${command.body.expected_revision}`,
          )
        } catch {
          /* The pinned version may be stale; replay still checks it server-side. */
        }
      }
      if (live && mounted.current) {
        setPreview(value)
        setName(command?.body.name ?? value.document.name)
        setTarget(previous)
        setConfirmed(!!command?.body.target_id)
      }
    }
    void restore()
      .catch((cause) => {
        if (live && mounted.current) setError((cause as Error).message)
      })
      .finally(() => {
        if (live && mounted.current) setBusy(false)
      })
    return () => {
      live = false
    }
  }, [stageKey, pendingKey, resumeEpoch])
  async function validate() {
    if (flight.current || !file || pending) return
    flight.current = true
    setBusy(true)
    setError('')
    try {
      if (!identity && !guest.trim())
        throw new Error('Nhập tên hiển thị để tạo phiên giữ bản xem trước.')
      if (!/\.(zip|json)$/i.test(file.name)) throw new Error('Chọn tệp có đuôi .json hoặc .zip.')
      const zip = file.name.toLowerCase().endsWith('.zip')
      if (file.size > (zip ? 34 : 1) * 1024 * 1024)
        throw new Error(zip ? 'ZIP tối đa 34 MiB.' : 'JSON tối đa 1 MiB.')
      const actor = await ensureGuest(guest)
      if (!mounted.current) return
      const result = await api<Preview>('/api/role-library/imports/preview', {
        method: 'POST',
        body: file,
        headers: { 'Content-Type': zip ? 'application/zip' : 'application/json' },
      })
      if (!mounted.current) return
      writeDraft(draftKey(actor.id, 'role-library', 'import-stage'), result.id)
      setPreview(result)
      setName(result.document.name)
      setConfirmed(false)
      setTarget(null)
    } catch (cause) {
      if (!mounted.current) return
      setError((cause as Error).message)
    } finally {
      if (mounted.current) {
        flight.current = false
        setBusy(false)
      }
    }
  }
  async function commit() {
    if ((!preview && !pending) || flight.current) return
    flight.current = true
    setBusy(true)
    setError('')
    const payload = {
      name: name.trim(),
      target_id: target?.id ?? null,
      expected_revision: target ? Number(target.revision) : null,
    }
    const operation: PendingImport = pending ?? {
      stage_id: preview!.id,
      body: {
        ...payload,
        client_request_id: requestId({ owner: identity?.id, import: preview!.id, ...payload }).id,
      },
    }
    setPending(operation)
    storePending(pendingKey, operation)
    try {
      const detail = await api<LibraryDetail>(
        `/api/role-library/imports/${operation.stage_id}/commit`,
        { method: 'POST', body: jsonBody(operation.body) },
      )
      if (!mounted.current) return
      clearOperation(operation)
      setPreview(null)
      onSaved(detail)
    } catch (cause) {
      if (!mounted.current) return
      if (cause instanceof ApiError && cause.status < 500 && cause.status !== 429) {
        storePending(pendingKey, null)
        setPending(null)
        if ([404, 410].includes(cause.status)) {
          writeDraft(stageKey, '')
          setPreview(null)
        }
      }
      setError((cause as Error).message)
    } finally {
      if (mounted.current) {
        flight.current = false
        setBusy(false)
      }
    }
  }
  return (
    <>
      <LibraryDialog
        title="Nhập bộ role"
        busy={busy}
        onClose={onClose}
        footer={
          pending ? (
            <button type="button" disabled={busy} onClick={() => void commit()}>
              Thử lại lệnh đã gửi
            </button>
          ) : preview ? (
            <button
              type="button"
              disabled={busy || !name.trim() || (!!target && !confirmed)}
              onClick={() => void commit()}
            >
              {busy ? 'Đang lưu…' : target ? 'Lưu phiên bản thay thế' : 'Lưu thành bộ mới'}
            </button>
          ) : (
            <button type="button" disabled={busy || !file} onClick={() => void validate()}>
              {busy ? 'Đang kiểm tra…' : 'Kiểm tra và xem trước'}
            </button>
          )
        }
      >
        {pending && (
          <p className="rla-status">
            Lệnh nhập chưa có xác nhận trên trình duyệt này. Kiểm tra hoặc thử lại đúng lệnh cũ để
            tránh tạo thêm bộ.{' '}
            <button
              type="button"
              disabled={busy}
              onClick={() => setResumeEpoch((value) => value + 1)}
            >
              Kiểm tra thao tác đã gửi
            </button>
          </p>
        )}
        {!preview ? (
          <>
            <p>JSON tối đa 1 MiB; ZIP kèm icon tối đa 34 MiB. Chưa ghi bộ ở bước xem trước.</p>
            {!identity && (
              <label>
                Tên hiển thị
                <input
                  maxLength={DISPLAY_NAME_MAX * 2}
                  value={guest}
                  onChange={(e) => setGuest(limitName(e.target.value, DISPLAY_NAME_MAX))}
                />
              </label>
            )}
            <label>
              Chọn tệp JSON hoặc ZIP
              <input
                type="file"
                accept=".json,.zip,application/json,application/zip"
                disabled={busy || !!pending}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
          </>
        ) : (
          <>
            <p>
              {preview.role_count} role · {preview.icon_count} icon riêng ·{' '}
              {(preview.icon_bytes / 1024).toFixed(0)} KiB ảnh. Bản xem trước hết hạn lúc{' '}
              {new Date(preview.expires_at).toLocaleTimeString('vi-VN')}.
            </p>
            <label>
              Tên bộ nhập
              <input
                maxLength={80}
                value={name}
                disabled={busy || !!pending}
                onChange={(e) => setName(limitName(e.target.value, 40))}
              />
            </label>
            <p>
              Cách phát:{' '}
              {preview.document.distribution_preferences.mode === 'draft'
                ? 'Chọn 1–3'
                : 'Ngẫu nhiên'}{' '}
              · {preview.document.distribution_preferences.candidate_keys.length} ứng viên.
            </p>
            <div className="rla-preview">
              {preview.document.roles.map((role) => (
                <details key={role.key}>
                  <summary>
                    <img
                      width={32}
                      height={32}
                      alt=""
                      src={
                        (role as typeof role & { asset_key?: string }).asset_key
                          ? preview.thumbnails[
                              (role as typeof role & { asset_key: string }).asset_key
                            ]
                          : libraryIcon(role)
                      }
                    />{' '}
                    {role.name} · {role.faction_label} · {role.quantity} bản
                  </summary>
                  <p>{role.description}</p>
                  <p>
                    Yêu cầu: {role.request_phases.join(', ') || 'không chủ động'}; soi ra:{' '}
                    {role.seer_result}; chat quản trò:{' '}
                    {role.host_contact.can_initiate
                      ? role.host_contact.initiate_phases.join(', ')
                      : 'chỉ khi được hỏi'}
                    ; liên hệ khi chết: {role.host_contact.when_dead ? 'có' : 'không'}.
                  </p>
                </details>
              ))}
            </div>
            <p>
              Đích:{' '}
              {target
                ? `${target.document.name} · bản ${pending?.body.expected_revision ?? target.revision} → bản ${Number(pending?.body.expected_revision ?? target.revision) + 1}`
                : pending?.body.target_id
                  ? 'Bộ đích đã chọn ở lệnh trước'
                  : 'Bộ mới, giữ nguyên các bộ đã có'}
            </p>
            <button type="button" disabled={busy || !!pending} onClick={() => setPicker(true)}>
              Chọn bộ để thay thế…
            </button>
            {target && (
              <>
                <p>
                  Tên bộ: {target.document.name} → {name}. Thay toàn bộ{' '}
                  {target.document.roles.length} role bằng {preview.role_count} role.
                </p>
                <RoleDiff before={target.document.roles} after={preview.document.roles} by="key" />
                <p>
                  Cách phát: {target.document.distribution_preferences.mode} →{' '}
                  {preview.document.distribution_preferences.mode}; kho ứng viên:{' '}
                  {target.document.distribution_preferences.candidate_keys.length} →{' '}
                  {preview.document.distribution_preferences.candidate_keys.length} role.
                </p>
                <label>
                  <input
                    type="checkbox"
                    checked={confirmed}
                    disabled={busy || !!pending}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />{' '}
                  Tôi đã xem và đồng ý thay toàn bộ bộ đích.
                </label>
                <button
                  type="button"
                  disabled={busy || !!pending}
                  onClick={() => {
                    setTarget(null)
                    setConfirmed(false)
                  }}
                >
                  Lưu bộ mới thay vì ghi đè
                </button>
              </>
            )}
            <button
              type="button"
              disabled={busy || !!pending}
              onClick={() => {
                setPreview(null)
                setTarget(null)
                writeDraft(stageKey, '')
              }}
            >
              Chọn tệp khác
            </button>
          </>
        )}
        {error && <p role="alert">{error}</p>}
        {!preview && !busy && readDraft(stageKey) && !pending && (
          <button type="button" onClick={() => setResumeEpoch((value) => value + 1)}>
            Tải lại bản xem trước
          </button>
        )}
      </LibraryDialog>
      {picker && (
        <LibraryPicker
          identity={identity}
          onClose={() => setPicker(false)}
          onPick={(source, detail) => {
            if (source.kind !== 'saved') {
              setError('Chỉ thay thế bộ cá nhân, không sửa mẫu game.')
              return
            }
            setTarget(detail)
            setPicker(false)
            setConfirmed(false)
          }}
        />
      )}
    </>
  )
}
