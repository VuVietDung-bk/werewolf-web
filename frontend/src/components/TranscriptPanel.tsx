import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, type Room, type TranscriptEvent, type TranscriptPage } from '../api'
import { eventTitle, summary, groupEvents } from '../transcriptPresentation'
import { NoticeGlyph } from './StoryGlyph'

const categories = [
  ['all', 'Tất cả'], ['role_set', 'Bộ role'], ['roles', 'Chọn và phát role'], ['role', 'Role và yêu cầu'],
  ['chat', 'Chat'], ['vote', 'Vote'], ['player', 'Người chơi và ghi chú'],
  ['event', 'Thông báo và đính chính'], ['content', 'Sửa và xóa'],
  ['game', 'Diễn biến trận'], ['member', 'Thành viên'], ['room', 'Phòng'],
] as const
type Category = typeof categories[number][0]

function glyphKind(item: TranscriptEvent): Parameters<typeof NoticeGlyph>[0]['kind'] {
  if (item.kind.includes('correction') || item.kind.startsWith('content.') || item.kind === 'chat.revised') return 'correction'
  if (item.kind.startsWith('vote.')) return 'vote'
  if (item.kind.includes('death') || item.kind === 'player.kill') return 'death'
  if (item.kind.includes('revive') || item.kind.includes('revival')) return 'revival'
  if (item.kind.startsWith('role')) return 'role'
  if (item.kind.includes('disposition')) return 'sealed'
  return 'general'
}

function phase(item: TranscriptEvent): string {
  if (item.phase_type === 'day') return `Ngày ${item.round_number}`
  if (item.phase_type === 'night') return `Đêm ${item.round_number}`
  return 'Trước trận'
}

export default function TranscriptPanel({ room, requestId }: { room: Room; requestId?: string }) {
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<Category>('all')
  const [data, setData] = useState<TranscriptPage | null>(null)
  const [events, setEvents] = useState<TranscriptEvent[]>([])
  const [cursor, setCursor] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const [reload,setReload]=useState(0)
  const generation=useRef(0),pageFlight=useRef(false),moreController=useRef<AbortController|null>(null),list=useRef<HTMLOListElement>(null)
  const params = new URLSearchParams({ category, q: query })
  if(requestId)params.set('request_id',requestId)
  useEffect(() => {
    const token=++generation.current,controller=new AbortController()
    moreController.current?.abort();pageFlight.current=false
    setLoading(true)
    setError('')
    setData(null)
    setEvents([]);setCursor(null)
    if(list.current)list.current.scrollTop=0
    void api<TranscriptPage>(`/api/rooms/${room.id}/transcript?${params.toString()}&limit=50`,{signal:controller.signal})
      .then((page) => {
        if (generation.current!==token) return
        setData(page)
        setEvents(page.events)
        setCursor(page.next_after_sequence)
      })
      .catch((reason: unknown) => { if (generation.current===token&&!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Không tải được nhật ký.') })
      .finally(() => { if (generation.current===token) setLoading(false) })
    return()=>{controller.abort();moreController.current?.abort();if(generation.current===token)generation.current++}
  }, [room.id, room.version, category, query,reload,requestId])

  async function more() {
    if (cursor === null || loading || pageFlight.current) return
    const token=generation.current,controller=new AbortController()
    moreController.current=controller;pageFlight.current=true
    setLoading(true);setError('')
    try {
      const page = await api<TranscriptPage>(`/api/rooms/${room.id}/transcript?${params.toString()}&limit=50&after_sequence=${cursor}`,{signal:controller.signal})
      if(generation.current!==token||controller.signal.aborted)return
      setEvents(current=>[...current,...page.events.filter(item=>!current.some(old=>old.id===item.id))])
      setCursor(page.next_after_sequence)
    } catch (reason) { if(generation.current===token&&!controller.signal.aborted)setError(reason instanceof Error ? reason.message : 'Không tải được nhật ký.') }
    finally {if(generation.current===token){setLoading(false);pageFlight.current=false;moreController.current=null}}
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setQuery(search.trim())
  }

  function findEvent(id: string) {
    setSearch(id)
    setCategory('all')
    setQuery(id)
  }

  const exportParams = new URLSearchParams({ category, q: query })
  if(requestId)exportParams.set('request_id',requestId)
  const endedAt = data?.info.ended_at ?? room.ended_at
  const deleteAt = endedAt ? new Date(new Date(endedAt).getTime() + 90 * 24 * 60 * 60 * 1000) : null
  return <section className="transcript-screen" aria-labelledby="transcript-title">
    <header className="transcript-header phase-night">
      <span className="eyebrow">SAU TRẬN · HỒ SƠ LÀNG</span>
      <h2 id="transcript-title">Nhật ký toàn bộ ván</h2>
      <p>{data?.info.result_label ?? room.result_label}{data?.info.result_reason ? ` · ${data.info.result_reason}` : ''}</p>
    </header>
    <details className="transcript-policy"><summary>Phạm vi công bố và lưu trữ</summary>
    <p className="transcript-limitation">{data?.info.limitation ?? 'Nhật ký ghi nhận thao tác trên web; không tự chứng minh quản trò xét luật đúng hoặc ghi nhận hành động ngoài web.'}</p>
    {deleteAt && <p className="transcript-limitation">Phòng và nhật ký trên web đủ hạn xóa từ {deleteAt.toLocaleString('vi-VN')} (90 ngày sau khi kết thúc ván). Bản sao DB được giữ tối đa 7 ngày từ lúc sao lưu. Hãy tải JSON hoặc CSV trước thời điểm này.</p>}
    </details>
    {requestId&&<p className="transcript-request-scope">Đang xem lịch sử của yêu cầu đã chọn, gồm lần gửi, phản hồi, rút và thao tác liên kết. <button type="button" onClick={()=>window.history.back()}>Quay lại</button> <a href="#management/history">Xem toàn bộ nhật ký</a></p>}
    <form className="transcript-filters" onSubmit={submit}>
      <label>Loại sự kiện
        <select aria-label="Loại sự kiện" value={category} onChange={(event) => setCategory(event.target.value as Category)}>
          {categories.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <label>Tìm trong nhật ký
        <input value={search} maxLength={120} onChange={(event) => setSearch(event.target.value)} placeholder="Tên, nội dung, mã sự kiện…" />
      </label>
      <button type="submit">Tìm</button>
    </form>
    <div className="transcript-tools">
      <span>{data ? `${data.total} sự kiện · đang xem ${events.length}` : loading?'Đang tải nhật ký…':'Chưa tải được nhật ký'}</span>
      {data && <div className="transcript-downloads">
        <a href={`/api/rooms/${room.id}/transcript/export?${exportParams.toString()}&format=json`} download>Tải JSON</a>
        <a href={`/api/rooms/${room.id}/transcript/export?${exportParams.toString()}&format=csv`} download>Tải CSV</a>
      </div>}
    </div>
    {error && <p role="alert" className="form-message">{error} <button type="button" onClick={()=>setReload(value=>value+1)}>Tải lại nhật ký</button></p>}
    {data && events.length === 0 && <p>Không tìm thấy sự kiện phù hợp.</p>}
    {data && <ol ref={list} className="transcript-list" aria-label="Sự kiện trong nhật ký">
      {groupEvents(events).map(group=>{const render=(item:TranscriptEvent)=><li key={item.id} id={`event-${item.id}`} className={`transcript-item ${item.phase_type === 'day' ? 'is-day' : item.phase_type === 'night' ? 'is-night' : ''}`}>
        <div className="transcript-icon"><NoticeGlyph kind={glyphKind(item)} size={26} /></div>
        <article>
          <header><span className="transcript-phase">{phase(item)}</span><span>#{item.sequence}</span>
            <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('vi-VN')}</time></header>
          <h3>{eventTitle(item)}</h3>
          <p className="transcript-meta">{item.actor_name ?? 'Hệ thống'}{item.subject_name ? ` · ${item.subject_name}` : ''} · {item.visibility === 'room' ? 'Công khai trong phòng' : 'Kín trong trận'}</p>
          {summary(item, data.info) && <p className="transcript-summary">{summary(item, data.info)}</p>}
          {item.reason && <p className="transcript-reason"><strong>Lý do:</strong> {item.reason}</p>}
          {item.related_event_ids.length > 0 && <p className="transcript-links">Liên quan: {item.related_event_ids.map((id) => <button key={id} type="button" onClick={() => findEvent(id)} title={id}>#{id.slice(0, 8)}</button>)}</p>}
          <details><summary>Dữ liệu gốc · {item.kind}</summary>
            <p>Mã sự kiện: <code>{item.id}</code>{item.client_request_id ? ` · Mã yêu cầu: ${item.client_request_id}` : ''}</p>
            {Object.keys(item.references).length > 0 && <p>Tham chiếu: {Object.entries(item.references).map(([id, name]) => `${name} (${id})`).join(' · ')}</p>}
            {(item.before !== null || item.after !== null) && <div className="transcript-comparison">
              {item.before !== null && <div><strong>Trước</strong><pre>{JSON.stringify(item.before, null, 2)}</pre></div>}
              {item.after !== null && <div><strong>Sau</strong><pre>{JSON.stringify(item.after, null, 2)}</pre></div>}
            </div>}
            <pre>{JSON.stringify(item.payload, null, 2)}</pre>
          </details>
        </article>
      </li>;return group.length===1?render(group[0]):<li key={`group-${group[0].id}`} className="transcript-action-group"><details><summary><strong>{eventTitle(group[0])}</strong> · {group.length} sự kiện cùng thao tác<span>{summary(group[0],data.info)}</span></summary><ol>{group.map(render)}</ol></details></li>})}
    </ol>}
    {cursor !== null && <button className="button-secondary transcript-more" type="button" disabled={loading} onClick={() => void more()}>{loading ? 'Đang tải…' : 'Tải thêm sự kiện'}</button>}
  </section>
}
