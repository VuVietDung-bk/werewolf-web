import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, jsonBody, type Role, type Room } from '../../api'
import { ICON_CHOICES, builtinIconUrl, roleIconUrl } from '../../roleIcons'
import { keepDialogFocus } from '../chat/dialogFocus'
import RoleIcon from '../RoleIcon'
import { blankRole, loadRoleDraft, roleDraftKey, storeRoleDraft, type RoleDraft } from './roleDrafts'

const phaseName = (phase: string) => phase === 'day' ? 'ngày' : 'đêm'

type EditorProps = {
  scope: string; ownerId: string; role: Role | null; roles: Role[]
  uploadHelp?: string
  iconUrl: (role: RoleDraft) => string
  upload: (file: File) => Promise<{id: string}>
  save: (draft: RoleDraft) => Promise<void>
  onClose: () => void
}
export default function RoleEditorDialog({room, role, roles, onSaved, onClose}: {
  room: Room; role: Role | null; roles: Role[]; onSaved: () => Promise<void>; onClose: () => void
}) {
  return <RoleEditorForm scope={room.id} ownerId={room.host_id} role={role} roles={roles} onClose={onClose}
    iconUrl={draft => roleIconUrl(draft, room.id)}
    upload={file => api(`/api/rooms/${room.id}/icons`,{method:'POST',body:file,headers:{'Content-Type':file.type}})}
    save={async draft => {
      await api(`/api/rooms/${room.id}/roles${role ? '/'+role.id : ''}`,{method:role?'PUT':'POST',body:jsonBody(draft)})
      await onSaved()
    }}/>
}

export function RoleEditorForm({scope, ownerId, role, roles, iconUrl, upload, save, onClose, uploadHelp}: EditorProps) {
  const key = roleDraftKey(ownerId, scope, role?.id ?? 'new')
  const [draft, setDraft] = useState<RoleDraft>(() => loadRoleDraft(key) ?? (role ? { ...role } : blankRole))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [iconError, setIconError] = useState('')
  const [fields, setFields] = useState<Record<string, string>>({})
  const dialog = useRef<HTMLDialogElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const mounted = useRef(false)
  const saveDraft = useRef(true)
  const original = useRef(JSON.stringify(role ? { ...role } : blankRole))
  const trigger = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    mounted.current = true
    trigger.current = document.activeElement as HTMLElement
    dialog.current?.showModal()
    form.current?.querySelector<HTMLInputElement>('#role-name')?.focus()
    return () => { mounted.current = false; dialog.current?.close(); trigger.current?.isConnected && trigger.current.focus() }
  }, [])
  useEffect(() => {
    if (saveDraft.current) storeRoleDraft(key, JSON.stringify(draft) !== original.current ? draft : null)
  }, [key, draft])
  function dismiss(discard: boolean) {
    if (busy) return
    if (discard) { saveDraft.current = false; storeRoleDraft(key, null) }
    onClose()
  }
  function togglePhase(field: 'request_phases' | 'initiate_phases', phase: 'day' | 'night') {
    if (field === 'request_phases') setDraft(item => ({ ...item, request_phases: item.request_phases.includes(phase) ? item.request_phases.filter(p => p !== phase) : [...item.request_phases, phase] }))
    else setDraft(item => ({ ...item, host_contact: { ...item.host_contact, initiate_phases: item.host_contact.initiate_phases.includes(phase) ? item.host_contact.initiate_phases.filter(p => p !== phase) : [...item.host_contact.initiate_phases, phase] } }))
  }
  async function uploadIcon(file?: File) {
    if (!file || busy) return
    setIconError('')
    if (!['image/png', 'image/webp', 'image/jpeg'].includes(file.type) || file.size > 1024 * 1024) {
      setIconError('Chọn PNG, WebP hoặc JPEG tĩnh tối đa 1 MiB và 512 × 512 px.'); return
    }
    setBusy(true)
    try {
      const uploaded = await upload(file)
      if (mounted.current) setDraft(current => ({ ...current, icon_key: 'upload', icon_id: uploaded.id }))
    } catch (cause) { if (mounted.current) setIconError(cause instanceof Error ? cause.message : 'Không tải được icon.') }
    finally { if (mounted.current) setBusy(false) }
  }
  async function saveRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const errors: Record<string, string> = {}
    for (const [field, label, max] of [['name', 'Tên role', 80], ['description', 'Mô tả', 4000], ['faction_label', 'Phe', 80], ['seer_result', 'Kết quả Tiên tri soi ra', 80]] as const) {
      if (!draft[field].trim()) errors[field] = `${label} không được để trống.`
      else if (draft[field].length > max) errors[field] = `${label} tối đa ${max} ký tự.`
    }
    if (roles.some(item => item.id !== role?.id && item.name.toLocaleLowerCase('vi') === draft.name.trim().toLocaleLowerCase('vi'))) errors.name = 'Tên role đã có trong bộ này.'
    if (draft.host_contact.can_initiate && !draft.host_contact.initiate_phases.length) errors.permissions = 'Chọn ít nhất một pha được mở chat quản trò.'
    if (draft.request_when_dead && !draft.request_phases.length) errors.permissions = 'Yêu cầu khi chết cần ít nhất một pha được phép.'
    setFields(errors); setError('')
    if (Object.keys(errors).length) {
      requestAnimationFrame(() => form.current?.querySelector<HTMLElement>('[aria-invalid="true"], .role-permission-error')?.focus())
      return
    }
    setBusy(true)
    try {
      // Quantity is edited at the library row; an old form draft must not overwrite it.
      const quantity = roles.find(item => item.id === role?.id)?.quantity ?? 0
      const {id: _id, ...clean} = draft as Role
      await save({ ...clean, quantity })
      saveDraft.current = false; storeRoleDraft(key, null)
      if (mounted.current) onClose()
    } catch (cause) {
      if (!mounted.current) return
      if (cause instanceof ApiError && cause.status === 409 && cause.message.includes('Tên role')) {
        setFields({ name: cause.message }); requestAnimationFrame(() => form.current?.querySelector<HTMLElement>('#role-name')?.focus())
      } else setError(cause instanceof Error ? cause.message : 'Không lưu được role. Nháp vẫn được giữ lại.')
    } finally { if (mounted.current) setBusy(false) }
  }
  return <dialog ref={dialog} className="role-dialog" aria-labelledby="role-dialog-title" onKeyDown={keepDialogFocus}
    onCancel={event => { event.preventDefault(); dismiss(false) }}>
      <form ref={form} className="role-modal-form" noValidate onSubmit={saveRole}>
        <div className="role-modal-head"><div><span className="eyebrow">THIẾT LẬP ROLE</span><h3 id="role-dialog-title">{role ? 'Sửa role' : 'Thêm role mới'}</h3></div>
          <button type="button" className="button-secondary" aria-label="Đóng hộp thoại" disabled={busy} onClick={() => dismiss(false)}>✕</button></div>
        <fieldset disabled={busy} className="role-modal-body stack-form">
          <label htmlFor="role-name">Tên role</label><input id="role-name" autoFocus name="name" aria-invalid={!!fields.name} aria-describedby={fields.name ? "role-name-error" : undefined} value={draft.name} maxLength={80} required onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
          {fields.name && <p className="role-field-error" id="role-name-error">{fields.name}</p>}
          <label htmlFor="role-description">Mô tả đầy đủ điều kiện, giới hạn và cách dùng</label>
          <textarea id="role-description" name="description" aria-invalid={!!fields.description} aria-describedby={fields.description ? "role-description-error" : undefined} value={draft.description} maxLength={4000} required rows={5} onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
          {fields.description && <p className="role-field-error" id="role-description-error">{fields.description}</p>}
        <div className="role-form-grid"><label>Phe<input name="faction_label" aria-label="Phe" aria-invalid={!!fields.faction_label} aria-describedby={fields.faction_label ? "role-faction-error" : undefined} value={draft.faction_label} maxLength={80} required onChange={(event) => setDraft({ ...draft, faction_label: event.target.value })} />{fields.faction_label && <span className="role-field-error" id="role-faction-error">{fields.faction_label}</span>}</label>
          <label>Tiên tri soi ra<input name="seer_result" aria-label="Tiên tri soi ra" aria-invalid={!!fields.seer_result} aria-describedby={fields.seer_result ? "role-seer-error" : undefined} value={draft.seer_result} list="seer-result-options" maxLength={80} required placeholder="Thiện, Ác, Không rõ…" onChange={(event) => setDraft({ ...draft, seer_result: event.target.value })} />{fields.seer_result && <span className="role-field-error" id="role-seer-error">{fields.seer_result}</span>}</label>
          <datalist id="seer-result-options"><option value="Thiện" /><option value="Ác" /><option value="Không rõ" /></datalist>
          <label>Đội chat (tùy chọn)<input value={draft.team_chat_label ?? ''} maxLength={80} onChange={(event) => setDraft({ ...draft, team_chat_label: event.target.value || null })} /></label>
          <label>Loại role<select aria-label="Loại role" value={draft.role_kind} onChange={(event) => { const kind = event.target.value as RoleDraft['role_kind']; setDraft({ ...draft, role_kind: kind,
            request_phases: kind === 'passive' ? [] : draft.request_phases,
            request_when_dead: kind === 'passive' ? false : draft.request_when_dead,
            host_contact: kind === 'passive' ? { ...draft.host_contact, can_initiate: false, initiate_phases: [] } : draft.host_contact }) }}>
            <option value="passive">Bị động</option><option value="active">Chủ động</option></select></label></div>
        {fields.permissions && <p className="role-field-error role-permission-error" tabIndex={-1} role="alert">{fields.permissions}</p>}
        {draft.role_kind === 'active' && <>
          <fieldset><legend>Pha được gửi yêu cầu tự do</legend>{(['day', 'night'] as const).map((phase) =>
            <label key={phase} className="consent"><input type="checkbox" checked={draft.request_phases.includes(phase)} onChange={() => togglePhase('request_phases', phase)} />{phaseName(phase)}</label>)}</fieldset>
          <label className="consent"><input type="checkbox" checked={draft.request_when_dead} onChange={(event) => setDraft({ ...draft, request_when_dead: event.target.checked })} />Được gửi yêu cầu khi đã chết</label>
          <label className="consent"><input type="checkbox" checked={draft.host_contact.can_initiate} onChange={(event) => setDraft({ ...draft, host_contact: { ...draft.host_contact, can_initiate: event.target.checked, initiate_phases: event.target.checked ? draft.host_contact.initiate_phases.length ? draft.host_contact.initiate_phases : ['day', 'night'] : [] } })} />Được tự mở chat quản trò</label>
          {draft.host_contact.can_initiate && <fieldset><legend>Pha được mở chat quản trò</legend>{(['day', 'night'] as const).map((phase) =>
            <label key={phase} className="consent"><input type="checkbox" checked={draft.host_contact.initiate_phases.includes(phase)} onChange={() => togglePhase('initiate_phases', phase)} />{phaseName(phase)}</label>)}</fieldset>}
        </>}
        <label className="consent"><input type="checkbox" checked={draft.host_contact.reply_allowed} onChange={(event) => setDraft({ ...draft, host_contact: { ...draft.host_contact, reply_allowed: event.target.checked } })} />Được trả lời khi quản trò mở chat trước</label>
        <label className="consent"><input type="checkbox" checked={draft.host_contact.when_dead} onChange={(event) => setDraft({ ...draft, host_contact: { ...draft.host_contact, when_dead: event.target.checked } })} />Được liên hệ quản trò khi đã chết</label>
<details className="role-icon-section"><summary><RoleIcon role={draft} srcOverride={iconUrl(draft)} size={32}/><span>Icon role · chọn hoặc tải ảnh</span></summary>
          <fieldset className="role-icon-picker"><legend>Icon role</legend>
            <div className="role-icon-choices">{ICON_CHOICES.map((choice) => <label key={choice.key} className={draft.icon_key === choice.key ? 'role-icon-choice selected' : 'role-icon-choice'}>
              <input type="radio" name="role-icon" checked={draft.icon_key === choice.key}
                onChange={() => setDraft((current) => ({ ...current, icon_key: choice.key, icon_id: null }))} />
              <img loading="lazy" src={choice.key === 'auto' ? iconUrl({ ...draft, icon_key: 'auto' }) : builtinIconUrl(choice.key)} alt="" width={40} height={40} />
              <span>{choice.label}</span>
            </label>)}</div>
            <label className="role-icon-upload">Tải icon từ máy (PNG/WebP/JPEG tĩnh, tối đa 1 MiB và 512 × 512 px)
              <input type="file" accept="image/png,image/webp,image/jpeg" disabled={busy}
                onChange={(event) => { void uploadIcon(event.target.files?.[0]); event.target.value = '' }} />
            </label>
            {draft.icon_key === 'upload' && draft.icon_id && <div className="role-icon-uploaded">
              <img loading="lazy" src={iconUrl(draft)} alt="Icon đã tải lên" width={48} height={48} />
              <span>Đang dùng icon đã tải lên</span></div>}
            {uploadHelp && <p className="role-draft-hint">{uploadHelp}</p>}
            {iconError && <p className="role-field-error" role="alert">{iconError}</p>}
          </fieldset>
        </details>
          {error && <p className="form-message" role="alert">{error}</p>}
        </fieldset>
        <div className="role-modal-footer"><small className="role-draft-hint">Đóng × hoặc Esc để giữ nháp trong trình duyệt này.</small><button type="button" className="button-secondary" disabled={busy} onClick={() => dismiss(true)}>Hủy nháp</button>
          <button type="submit" disabled={busy}>Lưu role</button></div>
      </form>
  </dialog>
}
