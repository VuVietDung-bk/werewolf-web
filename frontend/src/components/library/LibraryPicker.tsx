import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, type Identity } from '../../api'
import type { LibraryDetail, LibraryMeta, RoleSource } from '../../roleLibrary'
import LibraryDialog from './LibraryDialog'
import '../roles/roles.css'
import './library.css'
export default function LibraryPicker({
  identity,
  onPick,
  onClose,
}: {
  identity: Identity | null
  onPick: (source: RoleSource, detail: LibraryDetail) => void
  onClose: () => void
}) {
  const [kind, setKind] = useState<'builtin' | 'saved'>('builtin'),
    [rows, setRows] = useState<LibraryMeta[]>([]),
    [q, setQ] = useState(''),
    [cursor, setCursor] = useState<string | null>(null),
    [error, setError] = useState(''),
    [loading, setLoading] = useState(false),
    [epoch, setEpoch] = useState(0)
  const owner = identity?.id ?? null,
    ownerRef = useRef(owner),
    previousOwner = useRef(owner)
  ownerRef.current = owner
  useLayoutEffect(() => {
    if (previousOwner.current !== owner) {
      setRows([])
      setCursor(null)
      setLoading(false)
      setError('')
      if (!owner) setKind('builtin')
    }
    previousOwner.current = owner
  }, [owner])
  useEffect(() => {
    if (kind === 'saved' && !identity) {
      setRows([])
      setCursor(null)
      setLoading(false)
      return
    }
    let alive = true
    setLoading(true)
    setError('')
    setRows([])
    setCursor(null)
    const timer = setTimeout(() => {
      void api<LibraryMeta[] | { items: LibraryMeta[]; next_cursor: string | null }>(
        kind === 'builtin'
          ? '/api/role-library/templates'
          : `/api/role-library/sets?q=${encodeURIComponent(q)}`,
      )
        .then((data) => {
          if (alive) {
            setRows(Array.isArray(data) ? data : data.items)
            setCursor(Array.isArray(data) ? null : data.next_cursor)
          }
        })
        .catch((e) => {
          if (alive) setError(e.message)
        })
        .finally(() => {
          if (alive) setLoading(false)
        })
    }, 150)
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [kind, q, epoch, owner])
  async function pick(row: LibraryMeta) {
    const actor = ownerRef.current
    setLoading(true)
    setError('')
    try {
      const detail = await api<LibraryDetail>(
        kind === 'builtin'
          ? `/api/role-library/templates/${row.id}`
          : `/api/role-library/sets/${row.id}?revision=${row.revision}`,
      )
      if (actor !== ownerRef.current) return
      onPick({ kind, id: row.id, revision: String(detail.revision) }, detail)
    } catch (e) {
      if (actor === ownerRef.current) setError((e as Error).message)
    } finally {
      if (actor === ownerRef.current) setLoading(false)
    }
  }
  return (
    <LibraryDialog title="Chọn bộ role" onClose={onClose} busy={loading}>
      <div className="rla-tools">
        <button type="button" aria-pressed={kind === 'builtin'} onClick={() => setKind('builtin')}>
          Mẫu của game
        </button>
        <button
          type="button"
          disabled={!identity}
          aria-pressed={kind === 'saved'}
          onClick={() => setKind('saved')}
        >
          Bộ của tôi
        </button>
      </div>
      {!identity && <p>Lưu bộ ở trang chủ để chọn bộ cá nhân tại đây.</p>}
      {kind === 'saved' && (
        <label>
          Tìm bộ role
          <input value={q} maxLength={120} onChange={(e) => setQ(e.target.value)} />
        </label>
      )}
      {loading && <p role="status">Đang tải…</p>}
      {error && (
        <p role="alert">
          {error}{' '}
          <button type="button" onClick={() => setEpoch((e) => e + 1)}>
            Thử lại
          </button>
        </p>
      )}
      {!loading && !error && !rows.length && <p>Chưa có bộ role phù hợp.</p>}
      {rows.map((row) => (
        <div className="rla-set-row" key={row.id}>
          <div>
            <strong>{row.name}</strong>
            <p>
              {row.role_count} role · bản {row.revision}
            </p>
            <p>{row.description}</p>
          </div>
          <button type="button" disabled={loading} onClick={() => void pick(row)}>
            Chọn<span className="sr-only"> {row.name}</span>
          </button>
        </div>
      ))}
      {cursor && (
        <button
          type="button"
          disabled={loading}
          onClick={() => {
            setLoading(true)
            void api<{ items: LibraryMeta[]; next_cursor: string | null }>(
              `/api/role-library/sets?q=${encodeURIComponent(q)}&cursor=${encodeURIComponent(cursor)}`,
            )
              .then((data) => {
                setRows((r) => [...r, ...data.items])
                setCursor(data.next_cursor)
              })
              .catch((e) => setError(e.message))
              .finally(() => setLoading(false))
          }}
        >
          Tải thêm
        </button>
      )}
    </LibraryDialog>
  )
}
