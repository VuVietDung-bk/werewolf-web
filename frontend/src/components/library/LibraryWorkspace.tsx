import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, jsonBody, type Identity, type Role, type RoleCatalog } from '../../api'
import {
  blankDocument,
  editorRoles,
  libraryIcon,
  localDocument,
  type LibraryDetail,
  type LibraryDocument,
  type LibraryMeta,
  type RoleSource,
} from '../../roleLibrary'
import { draftKey, readDraft, writeDraft } from '../chat/drafts'
import { DISPLAY_NAME_MAX, limitName } from '../../nameLimits'
import { useRequestIds } from '../../useRequestIds'
import RoleLibrary from '../roles/RoleLibrary'
import { RoleEditorForm } from '../roles/RoleEditorDialog'
import LibraryDialog from './LibraryDialog'
import LibraryGlyph from './LibraryGlyph'
import ImportDialog from './ImportDialog'
import '../home/home.css'
import './library.css'

type Draft = { document: LibraryDocument; revision: number | null }
export default function LibraryWorkspace({
  identity,
  ensureGuest,
  onHome,
  onCreate,
  activeRoomName,
  sessionReset,
  sessionReady,
}: {
  activeRoomName?: string
  sessionReset: number
  sessionReady: boolean
  identity: Identity | null
  ensureGuest: (name: string) => Promise<Identity>
  onHome: (history?: boolean) => void
  onCreate: (source: RoleSource, detail: LibraryDetail) => void
}) {
  const hash = window.location.hash,
    [raw, query] = hash.slice(1).split('?', 2),
    [, section = 'templates', id] = raw.split('/'),
    params = new URLSearchParams(query)
  const mine = section === 'mine' || section === 'saved',
    editing = section === 'saved' || section === 'new',
    detailView = section === 'template' || editing
  const [rows, setRows] = useState<LibraryMeta[]>([]),
    [doc, setDoc] = useState<LibraryDocument | null>(null),
    [revision, setRevision] = useState<number | null>(null),
    [templateVersion, setTemplateVersion] = useState(''),
    [cursor, setCursor] = useState<string | null>(null),
    [count, setCount] = useState(0),
    [iconBytes, setIconBytes] = useState(0),
    [q, setQ] = useState(params.get('q') ?? ''),
    [loading, setLoading] = useState(false),
    [loadedKey, setLoadedKey] = useState(''),
    [loadError, setLoadError] = useState(''),
    [error, setError] = useState(''),
    [notice, setNotice] = useState(''),
    [epoch, setEpoch] = useState(0),
    [dirty, setDirty] = useState(false),
    [busy, setBusy] = useState(false),
    [editor, setEditor] = useState<Role | 'new' | null>(null),
    [quantities, setQuantities] = useState<Record<string, string>>({}),
    [modal, setModal] = useState<'guest' | 'delete' | 'export' | 'import' | 'reload' | null>(null),
    [guest, setGuest] = useState(''),
    [fallback, setFallback] = useState(false)
  const flight = useRef(false),
    requestId = useRequestIds(),
    main = useRef<HTMLElement>(null),
    anonymous = useRef<Draft | null>(null)
  const owner = identity?.id ?? 'anonymous',
    readKey = `${owner}:${sessionReset}:${hash}`,
    scope = `library:${section}:${id ?? (section === 'new' && params.get('draft') === 'recovered' ? 'recovered' : 'new')}`,
    key = draftKey(owner, 'role-library', scope),
    roles = doc ? editorRoles(doc) : []
  const previousSessionReset = useRef(sessionReset)
  const previousOwner = useRef(owner)
  const accessEpoch = useRef(0),
    downloadAbort = useRef<AbortController | null>(null)
  useLayoutEffect(() => {
    if (
      (previousOwner.current !== owner && previousOwner.current !== 'anonymous') ||
      previousSessionReset.current !== sessionReset
    ) {
      accessEpoch.current++
      downloadAbort.current?.abort()
      flight.current = false
      setBusy(false)
      setDoc(null)
      setRows([])
      setDirty(false)
      setModal(null)
      setEditor(null)
      setError('')
      setLoadError('')
    }
    previousOwner.current = owner
    previousSessionReset.current = sessionReset
  }, [owner, sessionReset])
  function go(path: string) {
    window.location.hash = 'library/' + path
  }
  function remember(document: LibraryDocument, base = revision) {
    setDoc(document)
    setDirty(true)
    setNotice('')
    const draft = { document, revision: base }
    writeDraft(key, JSON.stringify(draft))
    if (!identity) anonymous.current = draft
  }
  useEffect(() => setError(''), [hash])
  useEffect(() => setQ(params.get('q') ?? ''), [hash])
  useEffect(() => {
    let alive = true
    setLoading(true)
    setLoadError('')
    setNotice('')
    setEditor(null)
    setQuantities({})
    async function load() {
      if (flight.current) return
      if (section === 'saved' && !identity) {
        setDoc(null)
        setDirty(false)
        if (sessionReady)
          setLoadError(
            'Phiên khách đã lưu bộ này chưa được xác minh. Tạo phiên mới bằng cùng tên không khôi phục bộ cũ.',
          )
        return
      }
      if (detailView) {
        let saved: Draft | null = null
        try {
          const value = JSON.parse(readDraft(key))
          if (localDocument(value.document)) saved = value
        } catch {
          /* empty draft */
        }
        if (!saved && anonymous.current && section === 'new') saved = anonymous.current
        if (saved) {
          setDoc(saved.document)
          setRevision(saved.revision)
          setDirty(true)
          return
        }
        if (section === 'new') {
          setDoc(blankDocument())
          setRevision(null)
          setDirty(true)
          return
        }
        const result = await api<LibraryDetail>(
          section === 'template'
            ? `/api/role-library/templates/${encodeURIComponent(id ?? '')}`
            : `/api/role-library/sets/${encodeURIComponent(id ?? '')}`,
        )
        if (alive) {
          setDoc(result.document)
          setRevision(section === 'template' ? null : Number(result.revision))
          setTemplateVersion(String(result.revision))
          setDirty(false)
        }
      } else {
        setDoc(null)
        setRows([])
        setCursor(null)
        setDirty(false)
        if (section === 'mine' && !identity) {
          setLoading(false)
          return
        }
        const result = await api<
          | LibraryMeta[]
          | { items: LibraryMeta[]; next_cursor: string | null; count: number; icon_bytes: number }
        >(
          section === 'mine'
            ? `/api/role-library/sets?q=${encodeURIComponent(params.get('q') ?? '')}`
            : '/api/role-library/templates',
        )
        if (!Array.isArray(result)) {
          const countKey = draftKey(owner, 'role-library', 'loaded-count:' + hash),
            desired = Math.min(50, Math.max(20, Number(readDraft(countKey)) || 20))
          while (result.next_cursor && result.items.length < desired && alive) {
            const page = await api<{ items: LibraryMeta[]; next_cursor: string | null }>(
              `/api/role-library/sets?q=${encodeURIComponent(params.get('q') ?? '')}&cursor=${encodeURIComponent(result.next_cursor)}`,
            )
            result.items.push(...page.items)
            result.next_cursor = page.next_cursor
          }
        }
        if (alive) {
          setRows(Array.isArray(result) ? result : result.items)
          setCursor(Array.isArray(result) ? null : result.next_cursor)
          if (!Array.isArray(result)) {
            setCount(result.count)
            setIconBytes(result.icon_bytes)
          }
        }
      }
    }
    void load()
      .catch((e) => {
        if (alive) setLoadError(e.message)
      })
      .finally(() => {
        if (alive) {
          setLoading(false)
          setLoadedKey(readKey)
        }
      })
    return () => {
      alive = false
    }
  }, [hash, identity?.id, epoch, sessionReset, sessionReady])
  useEffect(() => {
    if (!dirty) return
    const before = (e: BeforeUnloadEvent) => {
      e.preventDefault()
    }
    window.addEventListener('beforeunload', before)
    return () => window.removeEventListener('beforeunload', before)
  }, [dirty])
  useLayoutEffect(() => {
    const element = main.current
    // A hash change can render once with the previous route's loading=false.
    // Wait for this route's rows before restoring or recording scroll position.
    if (!element || loading || loadedKey !== readKey) return
    const scrollKey = draftKey(owner, 'role-library', 'scroll:' + hash)
    element.scrollTop = Number(readDraft(scrollKey)) || 0
    const remember = () => writeDraft(scrollKey, String(element.scrollTop))
    element.addEventListener('scroll', remember)
    return () => {
      element.removeEventListener('scroll', remember)
    }
  }, [readKey, loadedKey, loading])

  async function save() {
    if (!doc || flight.current) return
    if (!doc.name.trim()) {
      setError('Tên bộ role không được để trống.')
      document.querySelector<HTMLInputElement>('#library-set-name')?.focus()
      return
    }
    const epoch = accessEpoch.current
    flight.current = true
    setBusy(true)
    setError('')
    try {
      const actor = await ensureGuest(guest),
        payload = { document: doc, expected_revision: section === 'saved' ? revision : null }
      if (epoch !== accessEpoch.current) return
      writeDraft(
        draftKey(actor.id, 'role-library', scope),
        JSON.stringify({ document: doc, revision }),
      )
      const command = requestId({
        owner: actor.id,
        saveSet: section === 'saved' ? id : 'new',
        ...payload,
      })
      const result = await api<LibraryDetail>(
        section === 'saved' ? `/api/role-library/sets/${id}` : '/api/role-library/sets',
        {
          method: section === 'saved' ? 'PUT' : 'POST',
          body: jsonBody({ ...payload, client_request_id: command.id }),
        },
      )
      if (epoch !== accessEpoch.current) return
      command.acknowledge()
      writeDraft(key, '')
      writeDraft(draftKey(actor.id, 'role-library', scope), '')
      anonymous.current = null
      setDoc(result.document)
      setRevision(Number(result.revision))
      setDirty(false)
      setNotice('Đã lưu bộ role.')
      setModal(null)
      go('saved/' + result.id)
    } catch (e) {
      if (epoch === accessEpoch.current) setError((e as Error).message)
    } finally {
      if (epoch === accessEpoch.current) {
        flight.current = false
        setBusy(false)
      }
    }
  }
  async function destroy() {
    if (flight.current || !id) return
    const epoch = accessEpoch.current
    flight.current = true
    setBusy(true)
    setError('')
    try {
      const payload = { expected_revision: revision }
      const command = requestId({ owner, deleteSet: id, ...payload })
      await api(`/api/role-library/sets/${id}`, {
        method: 'DELETE',
        body: jsonBody({ ...payload, client_request_id: command.id }),
      })
      if (epoch !== accessEpoch.current) return
      command.acknowledge()
      writeDraft(key, '')
      setModal(null)
      setDirty(false)
      go('mine')
    } catch (e) {
      if (epoch === accessEpoch.current) setError((e as Error).message)
    } finally {
      if (epoch === accessEpoch.current) {
        flight.current = false
        setBusy(false)
      }
    }
  }
  async function download(format: 'json' | 'zip') {
    if (!id || dirty || flight.current) return
    const epoch = accessEpoch.current
    flight.current = true
    setBusy(true)
    setError('')
    const controller = new AbortController()
    downloadAbort.current = controller
    const timer = window.setTimeout(() => controller.abort(), 60000)
    try {
      const response = await fetch(
        `/api/role-library/sets/${id}/export?format=${format}&revision=${revision}&allow_fallback=${fallback}`,
        { signal: controller.signal },
      )
      if (!response.ok) {
        const body = await response.json()
        throw new Error(typeof body.detail === 'string' ? body.detail : 'Không xuất được bộ role.')
      }
      const blob = await response.blob()
      if (epoch !== accessEpoch.current) return
      const url = URL.createObjectURL(blob),
        link = document.createElement('a')
      link.href = url
      link.download = 'roles.' + format
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setModal(null)
    } catch (e) {
      if (epoch === accessEpoch.current) setError((e as Error).message)
    } finally {
      window.clearTimeout(timer)
      if (downloadAbort.current === controller) downloadAbort.current = null
      if (epoch === accessEpoch.current) {
        flight.current = false
        setBusy(false)
      }
    }
  }
  function copied() {
    if (!doc) return
    if (
      readDraft(draftKey(owner, 'role-library', 'library:new:new')) &&
      !window.confirm('Bạn có nháp bộ mới trên tab này. Thay nháp đó bằng bản sao này?')
    )
      return
    const next = { ...doc, name: limitName(doc.name, 30) + ' (bản sao)' }
    const target = draftKey(owner, 'role-library', 'library:new:new')
    writeDraft(target, JSON.stringify({ document: next, revision: null }))
    anonymous.current = { document: next, revision: null }
    go('new')
  }
  const visibleError = error || loadError
  const nav = (
    <>
      <button className="nav-item" onClick={() => onHome()}>
        ⌂ Phòng của tôi
      </button>
      <button className="nav-item active" aria-current="page" onClick={() => go('templates')}>
        <LibraryGlyph /> Bộ role
      </button>
      <button className="nav-item" onClick={() => onHome(true)}>
        ◷ Lịch sử
      </button>
    </>
  )
  const catalog: RoleCatalog = {
    name: doc?.name ?? '',
    roles,
    locked: !editing,
    distribution_mode: doc?.distribution_preferences.mode ?? null,
    draft_config: doc ? { candidate_role_ids: doc.distribution_preferences.candidate_keys } : null,
    catalog_version: 0,
    distribution_preferences: {},
  }
  return (
    <div className="home-ui rla-ui">
      <div className="app">
        <header className="topbar">
          <strong>Ma Sói</strong>
          <h1>Bộ role</h1>
          <span className="rla-account">{identity?.display_name ?? 'Chưa có phiên'}</span>
        </header>
        <div className="workspace">
          <aside className="sidebar">
            <nav className="navigation" aria-label="Điều hướng trang chủ">
              {nav}
            </nav>
            <div className="sidebar-footer">
              <p className="muted small">
                Bộ riêng gắn với phiên khách tối đa30 ngày từ lúc tạo. Xuất ZIP để mang sang máy
                khác; cùng tên không khôi phục phiên cũ.
              </p>
            </div>
          </aside>
          <nav className="mobile-nav" aria-label="Điều hướng trang chủ trên điện thoại">
            {nav}
          </nav>
          <main className="main" ref={main} tabIndex={-1}>
            <div className="content">
              {!detailView && (
                <>
                  {readDraft(draftKey(owner, 'role-library', 'library:new:recovered')) && (
                    <p className="rla-status">
                      Còn nháp trước khi tạo phiên.{' '}
                      <button type="button" onClick={() => go('new?draft=recovered')}>
                        Tiếp tục nháp trước phiên
                      </button>
                    </p>
                  )}
                  {readDraft(draftKey(owner, 'role-library', 'library:new:new')) && (
                    <p className="rla-status">
                      Nháp bộ mới còn trên tab này.{' '}
                      <button type="button" onClick={() => go('new')}>
                        Tiếp tục nháp bộ
                      </button>
                    </p>
                  )}
                  <div className="rla-tools">
                    <button type="button" aria-pressed={!mine} onClick={() => go('templates')}>
                      Mẫu của game
                    </button>
                    <button type="button" aria-pressed={mine} onClick={() => go('mine')}>
                      Bộ của tôi
                    </button>
                    <button type="button" className="button primary" onClick={() => go('new')}>
                      Tạo bộ
                    </button>
                    <button
                      type="button"
                      className="button secondary"
                      onClick={() => setModal('import')}
                    >
                      <LibraryGlyph kind="file" /> Nhập từ file
                    </button>
                  </div>
                  {mine && identity && (
                    <>
                      <form
                        className="rla-tools"
                        onSubmit={(e) => {
                          e.preventDefault()
                          go('mine' + (q ? '?q=' + encodeURIComponent(q) : ''))
                        }}
                      >
                        <label htmlFor="library-query">Tìm bộ role</label>
                        <input
                          id="library-query"
                          type="search"
                          value={q}
                          maxLength={120}
                          onChange={(e) => setQ(e.target.value)}
                        />
                        <button>Tìm</button>
                      </form>
                      <p className="muted small">
                        {count}/50 bộ · {(iconBytes / 1024 / 1024).toFixed(1)}/64 MiB icon cá nhân
                      </p>
                    </>
                  )}
                  {mine && !identity && sessionReady && (
                    <p>
                      Chưa có phiên khách. Bạn có thể soạn bộ mới và tạo phiên khi lưu. Phiên cũ
                      không thể lấy lại bằng cùng tên.
                    </p>
                  )}
                  {!loading && !visibleError && identity && mine && !rows.length && (
                    <p>
                      <LibraryGlyph kind="empty" size={28} /> Chưa có bộ phù hợp. Tạo bộ mới hoặc
                      sao chép một mẫu của game.
                    </p>
                  )}
                  {rows.map((row) => (
                    <div className="rla-set-row" key={row.id}>
                      <LibraryGlyph size={32} />
                      <div>
                        <strong>{row.name}</strong>
                        {mine &&
                          readDraft(draftKey(owner, 'role-library', `library:saved:${row.id}`)) && (
                            <p className="rla-status">Có nháp chưa lưu trên tab này</p>
                          )}
                        <p>
                          {row.role_count} role · bản {row.revision}
                        </p>
                        <p>{row.description}</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => go((mine ? 'saved/' : 'template/') + row.id)}
                      >
                        {mine ? 'Mở bộ' : 'Xem mẫu'}
                        <span className="sr-only"> {row.name}</span>
                      </button>
                    </div>
                  ))}
                  {cursor && (
                    <button
                      type="button"
                      disabled={loading}
                      onClick={() => {
                        const epoch = accessEpoch.current
                        setLoading(true)
                        void api<{ items: LibraryMeta[]; next_cursor: string | null }>(
                          `/api/role-library/sets?q=${encodeURIComponent(q)}&cursor=${encodeURIComponent(cursor)}`,
                        )
                          .then((result) => {
                            if (epoch !== accessEpoch.current) return
                            setRows((rows) => {
                              const next = [...rows, ...result.items]
                              writeDraft(
                                draftKey(owner, 'role-library', 'loaded-count:' + hash),
                                String(next.length),
                              )
                              return next
                            })
                            setCursor(result.next_cursor)
                          })
                          .catch((e) => {
                            if (epoch === accessEpoch.current) setError(e.message)
                          })
                          .finally(() => {
                            if (epoch === accessEpoch.current) setLoading(false)
                          })
                      }}
                    >
                      Tải thêm bộ
                    </button>
                  )}
                </>
              )}
              {detailView && doc && !loading && (
                <>
                  {activeRoomName && (
                    <p className="muted small">
                      Bạn đang ở “{activeRoomName}”. Có thể chuẩn bị bộ tại đây; rời hoặc kết thúc
                      phòng đó trước khi tạo phòng mới.
                    </p>
                  )}
                  <div className="rla-editor-head">
                    <div className="rla-tools">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => go(editing ? 'mine' : 'templates')}
                      >
                        ← Danh sách bộ
                      </button>
                      <span className="rla-status" role="status">
                        {editing
                          ? dirty
                            ? 'Chưa lưu · nháp trên trình duyệt này'
                            : `Đã lưu · bản ${revision}`
                          : 'Mẫu chỉ đọc'}
                      </span>
                      {editing ? (
                        <button
                          type="button"
                          className="button primary"
                          disabled={busy || !dirty}
                          onClick={() => {
                            if (!identity) setModal('guest')
                            else void save()
                          }}
                        >
                          Lưu bộ
                        </button>
                      ) : (
                        <button type="button" onClick={copied}>
                          Sao chép để chỉnh
                        </button>
                      )}
                      <details
                        className="rla-action-menu"
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') e.currentTarget.open = false
                        }}
                        onClick={(e) => {
                          if ((e.target as HTMLElement).closest('button'))
                            e.currentTarget.open = false
                        }}
                      >
                        <summary>Các thao tác khác</summary>
                        <div>
                          {/* Secondary actions remain reachable without a tall mobile toolbar. */}
                          {section === 'saved' && (
                            <>
                              <button type="button" disabled={busy} onClick={copied}>
                                Sao chép bộ
                              </button>
                              <button
                                type="button"
                                disabled={busy || dirty}
                                onClick={() => setModal('export')}
                              >
                                Xuất file
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => setModal('delete')}
                              >
                                Xóa bộ
                              </button>
                            </>
                          )}
                          {section !== 'new' && (
                            <button
                              type="button"
                              disabled={busy || dirty || !!activeRoomName}
                              onClick={() =>
                                onCreate(
                                  {
                                    kind: section === 'template' ? 'builtin' : 'saved',
                                    id: id!,
                                    revision:
                                      section === 'template' ? templateVersion : String(revision),
                                  },
                                  {
                                    id: id!,
                                    revision: section === 'template' ? templateVersion : revision!,
                                    document: doc,
                                  },
                                )
                              }
                            >
                              Tạo phòng với bộ này
                            </button>
                          )}
                          {editing && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => setModal('reload')}
                            >
                              Bỏ nháp / tải lại…
                            </button>
                          )}
                        </div>
                      </details>
                    </div>
                  </div>
                  {editing ? (
                    <div className="rla-editor-fields">
                      <label>
                        Tên bộ role
                        <input
                          id="library-set-name"
                          value={doc.name}
                          maxLength={80}
                          onChange={(e) =>
                            remember({ ...doc, name: limitName(e.target.value, 40) })
                          }
                        />
                      </label>
                      <div>
                        <label htmlFor="library-description">Mô tả bộ</label>
                        <textarea
                          id="library-description"
                          value={doc.description}
                          maxLength={1000}
                          onChange={(e) => remember({ ...doc, description: e.target.value })}
                        />
                      </div>
                      <label>
                        Cách phát mặc định
                        <select
                          value={doc.distribution_preferences.mode}
                          onChange={(e) =>
                            remember({
                              ...doc,
                              distribution_preferences: {
                                ...doc.distribution_preferences,
                                mode: e.target.value as 'random' | 'draft',
                              },
                            })
                          }
                        >
                          <option value="random">Phát role ngẫu nhiên</option>
                          <option value="draft">Chọn 1 trong tối đa 3</option>
                        </select>
                      </label>
                      {doc.distribution_preferences.mode === 'draft' && (
                        <details>
                          <summary>
                            Kho ứng viên · {doc.distribution_preferences.candidate_keys.length}/
                            {roles.length}
                          </summary>
                          <button
                            type="button"
                            onClick={() =>
                              remember({
                                ...doc,
                                distribution_preferences: {
                                  mode: 'draft',
                                  candidate_keys: roles.map((r) => r.id),
                                },
                              })
                            }
                          >
                            Chọn tất cả role
                          </button>
                          {roles.map((role) => (
                            <label key={role.id}>
                              <input
                                type="checkbox"
                                checked={doc.distribution_preferences.candidate_keys.includes(
                                  role.id,
                                )}
                                onChange={(e) =>
                                  remember({
                                    ...doc,
                                    distribution_preferences: {
                                      mode: 'draft',
                                      candidate_keys: e.target.checked
                                        ? [...doc.distribution_preferences.candidate_keys, role.id]
                                        : doc.distribution_preferences.candidate_keys.filter(
                                            (k) => k !== role.id,
                                          ),
                                    },
                                  })
                                }
                              />
                              {role.name}
                            </label>
                          ))}
                        </details>
                      )}
                    </div>
                  ) : (
                    <>
                      <h2>{doc.name}</h2>
                      <p className="muted">{doc.description}</p>
                    </>
                  )}
                  <div className="rla-tools">
                    <p>
                      {roles.length}/100 role · {roles.reduce((n, r) => n + r.quantity, 0)} bản.
                      Luật được quản trò xét bằng tay.
                    </p>
                    {editing && (
                      <button
                        type="button"
                        disabled={roles.length >= 100}
                        onClick={() => setEditor('new')}
                      >
                        Thêm role
                      </button>
                    )}
                  </div>
                  <RoleLibrary
                    catalog={catalog}
                    editable={editing}
                    busy={busy}
                    iconUrl={libraryIcon}
                    quantities={quantities}
                    onQuantity={(id, value) => setQuantities((v) => ({ ...v, [id]: value }))}
                    onSaveQuantity={(e, role) => {
                      e.preventDefault()
                      const quantity = Number(quantities[role.id])
                      if (!Number.isInteger(quantity) || quantity < 0 || quantity > 30) return
                      remember({
                        ...doc,
                        roles: doc.roles.map((r) => (r.key === role.id ? { ...r, quantity } : r)),
                      })
                      setQuantities((v) => {
                        const copy = { ...v }
                        delete copy[role.id]
                        return copy
                      })
                    }}
                    onEdit={setEditor}
                    onDelete={(role) => {
                      if (window.confirm('Xóa role ' + role.name + ' khỏi nháp bộ?'))
                        remember({
                          ...doc,
                          roles: doc.roles.filter((r) => r.key !== role.id),
                          distribution_preferences: {
                            ...doc.distribution_preferences,
                            candidate_keys: doc.distribution_preferences.candidate_keys.filter(
                              (k) => k !== role.id,
                            ),
                          },
                        })
                    }}
                  />
                </>
              )}
              {!identity && !sessionReady && <p role="status">Đang kiểm tra phiên khách…</p>}
              {loading && <p role="status">Đang tải bộ role…</p>}
              {visibleError && (
                <p className="rla-error" role="alert">
                  {visibleError}{' '}
                  {section === 'saved' && identity && dirty && doc && (
                    <span>
                      Nháp vẫn được giữ. Có thể dùng Sao chép bộ để giữ một bản riêng, hoặc Bỏ nháp
                      / tải lại để đọc bản mới đã lưu.{' '}
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      setError('')
                      setEpoch((e) => e + 1)
                    }}
                  >
                    Thử tải lại
                  </button>
                </p>
              )}
              {notice && <p role="status">{notice}</p>}
            </div>
          </main>
        </div>
      </div>
      {editor !== null && doc && (
        <RoleEditorForm
          key={editor === 'new' ? 'new' : editor.id}
          scope={scope}
          ownerId={owner}
          uploadHelp="Icon riêng chưa thuộc bản đã lưu được giữ tối đa 7 ngày; hãy lưu bộ sau khi chỉnh."
          role={editor === 'new' ? null : editor}
          roles={roles}
          iconUrl={libraryIcon}
          onClose={() => setEditor(null)}
          upload={async (file) => {
            if (!identity)
              throw new Error(
                'Hãy lưu bộ và tạo phiên trước khi tải icon riêng. Bạn vẫn có thể chọn icon mẫu.',
              )
            return api('/api/role-library/icons', {
              method: 'POST',
              body: file,
              headers: { 'Content-Type': file.type },
            })
          }}
          save={async (role) => {
            const localKey = editor === 'new' ? crypto.randomUUID() : editor.id
            remember({
              ...doc,
              roles:
                editor === 'new'
                  ? [...doc.roles, { ...role, key: localKey }]
                  : doc.roles.map((r) => (r.key === localKey ? { ...role, key: localKey } : r)),
            })
          }}
        />
      )}
      {modal === 'import' && (
        <ImportDialog
          identity={identity}
          ensureGuest={ensureGuest}
          onClose={() => setModal(null)}
          onSaved={(result) => {
            setModal(null)
            go('saved/' + result.id)
          }}
        />
      )}
      {modal === 'guest' && (
        <LibraryDialog
          title="Lưu bộ vào phiên khách"
          busy={busy}
          onClose={() => setModal(null)}
          footer={
            <button type="button" disabled={busy || !guest.trim()} onClick={() => void save()}>
              Tạo phiên và lưu bộ
            </button>
          }
        >
          <p>
            Bộ gắn với phiên khách tối đa30 ngày từ lúc tạo trên trình duyệt này. Đăng xuất hoặc mất
            cookie chưa có cách lấy lại bằng cùng tên. Xuất ZIP để giữ bản sao.
          </p>
          <label>
            Tên hiển thị
            <input
              maxLength={DISPLAY_NAME_MAX * 2}
              value={guest}
              onChange={(e) => setGuest(limitName(e.target.value, DISPLAY_NAME_MAX))}
            />
          </label>
          {error && <p role="alert">{error}</p>}
        </LibraryDialog>
      )}
      {modal === 'delete' && (
        <LibraryDialog
          title="Xóa bộ role"
          busy={busy}
          onClose={() => setModal(null)}
          footer={
            <button type="button" disabled={busy} onClick={() => void destroy()}>
              Xóa bộ đã lưu
            </button>
          }
        >
          <p>
            Xóa “{doc?.name}” bản {revision} khỏi thư viện của bạn. Các bản đã sao chép vào phòng
            vẫn được giữ.
          </p>
          {error && <p role="alert">{error}</p>}
        </LibraryDialog>
      )}
      {modal === 'reload' && (
        <LibraryDialog
          title="Bỏ nháp và tải lại"
          onClose={() => setModal(null)}
          footer={
            <button
              type="button"
              onClick={() => {
                writeDraft(key, '')
                anonymous.current = null
                setDirty(false)
                setModal(null)
                setEpoch((e) => e + 1)
              }}
            >
              Bỏ nháp và tải lại
            </button>
          }
        >
          <p>Những thay đổi chưa lưu trên bộ này sẽ mất. Bản đã lưu trên server được giữ.</p>
        </LibraryDialog>
      )}
      {modal === 'export' && (
        <LibraryDialog
          title="Xuất bộ role"
          busy={busy}
          onClose={() => setModal(null)}
          footer={
            <>
              <button type="button" disabled={busy} onClick={() => void download('zip')}>
                Tải ZIP đầy đủ
              </button>
              <button
                type="button"
                disabled={busy || (!!doc?.roles.some((r) => r.icon_id) && !fallback)}
                onClick={() => void download('json')}
              >
                Tải JSON
              </button>
            </>
          }
        >
          <p>
            ZIP mang cả icon riêng, luật, số bản và tùy chọn phát. JSON chỉ chứa text và icon mẫu.
          </p>
          {doc?.roles.some((r) => r.icon_id) && (
            <label>
              <input
                type="checkbox"
                checked={fallback}
                onChange={(e) => setFallback(e.target.checked)}
              />{' '}
              Khi xuất JSON, thay icon đã tải bằng icon Role tự tạo.
            </label>
          )}
          {error && <p role="alert">{error}</p>}
        </LibraryDialog>
      )}
    </div>
  )
}
