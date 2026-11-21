import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type RoleRequest, type RoleRequestPage, type Room } from '../api'
import { useRoomSignal } from './RoomRealtime'
import { RequestGlyph } from './StoryGlyph'
import { requestStatus } from './chat/RoleRequestTools'
import { useRequestReview } from './management/RequestReviewContext'
import { filterRequests, mergeRequests } from './management/requestQueue'
import './management/requests.css'

export default function RoleRequestsPanel({room}:{room:Room}){
  const [requests,setRequests]=useState<RoleRequest[]>([]),[before,setBefore]=useState<number|null>(null)
  const [status,setStatus]=useState('open'),[search,setSearch]=useState('')
  const [loading,setLoading]=useState(true),[older,setOlder]=useState(false),[error,setError]=useState('')
  const refreshRef=useRef<()=>Promise<void>>(async()=>{}),openReview=useRequestReview()
  const signal=useRoomSignal(['role_requests']),base=`/api/rooms/${room.id}/role-requests`
  useEffect(()=>{
    let active=true,first=true,cursor=0,fetching=false,again=false
    setRequests([]);setBefore(null);setLoading(true);setError('')
    if(!room.is_host){setLoading(false);return}
    async function refresh(){
      if(fetching){again=true;return}
      fetching=true
      try{
        if(first){
          const page=await api<RoleRequestPage>(base+'?limit=50')
          if(!active)return
          setRequests(page.requests);setBefore(page.next_before_sequence);cursor=page.room_cursor;first=false
        }else{
          while(active){
            const page=await api<RoleRequestPage>(`${base}?after_updated_sequence=${cursor}&limit=50`)
            if(!active)return
            setRequests(current=>mergeRequests(current,page.requests))
            if(page.requests.length)cursor=page.requests.at(-1)!.updated_sequence
            if(page.next_after_sequence===null)break
            cursor=page.next_after_sequence
          }
        }
        if(active)setError('')
      }catch(cause){if(active)setError(cause instanceof Error?cause.message:'Không tải được yêu cầu.')}
      finally{fetching=false;if(active){setLoading(false);if(again){again=false;void refresh()}}}
    }
    refreshRef.current=refresh;void refresh()
    const timer=setInterval(()=>void refresh(),5000)
    return()=>{active=false;clearInterval(timer);refreshRef.current=async()=>{}}
  },[base,room.is_host])
  useEffect(()=>{void refreshRef.current()},[signal])
  const loadOlder=useCallback(async()=>{
    if(before===null||older)return
    setOlder(true)
    try{
      const page=await api<RoleRequestPage>(`${base}?before_sequence=${before}&limit=50`)
      setRequests(current=>mergeRequests(current,page.requests));setBefore(page.next_before_sequence)
    }catch(cause){setError(cause instanceof Error?cause.message:'Không tải được yêu cầu cũ.')}
    finally{setOlder(false)}
  },[base,before,older])
  if(!room.is_host)return <p>Yêu cầu của bạn nằm trong chat riêng với quản trò.</p>
  const visible=filterRequests(requests,status,search),pending=requests.filter(item=>['pending','in_review'].includes(item.status)).length
  return <section className="role-requests-panel request-queue" aria-labelledby="role-requests-title">
    <header><h2 id="role-requests-title">Yêu cầu dùng role</h2><p>{pending} chờ xử lý trong {requests.length} yêu cầu đã tải. Yêu cầu và phản hồi dùng chung với chat riêng.</p></header>
    <div className="request-queue-filters"><label>Tìm yêu cầu<input type="search" value={search} placeholder="Tên, role hoặc nội dung" onChange={event=>setSearch(event.target.value)}/></label>
      <label>Lọc trạng thái<select value={status} onChange={event=>setStatus(event.target.value)}><option value="open">Chưa hoàn tất</option><option value="all">Tất cả</option>{Object.entries(requestStatus).map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      <button type="button" onClick={()=>void refreshRef.current()}>Tải lại</button>
    </div>
    {error&&<p role="alert" className="form-message">{error} Các hàng đã tải có thể chưa cập nhật; popup sẽ kiểm tra lại trước khi xử lý.</p>}
    {loading&&<p role="status">Đang tải yêu cầu…</p>}
    <ol className="role-request-list" aria-label="Hàng đợi yêu cầu">{visible.map(item=><li key={item.id} data-request-id={item.id}>
      <div className="role-request-heading"><strong>{item.sender_name}</strong><span>{item.phase_type==='night'?'Đêm':'Ngày'} {item.round_number} · <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('vi-VN')}</time></span></div>
      <small>Role khi gửi: {item.role_name}</small><p>{item.text}</p>
      <span className="request-status"><RequestGlyph status={item.status} size={20}/>{requestStatus[item.status]??item.status}</span>
      {item.reply_text&&<p className="request-reply"><strong>Phản hồi quản trò:</strong> {item.reply_text}</p>}
      {!!item.linked_event_ids.length&&<small>Đã liên kết {item.linked_event_ids.length} thao tác.</small>}
      <button type="button" className="button-secondary" onClick={()=>openReview(item.id)}>{room.status==='playing'&&['pending','in_review'].includes(item.status)?'Xử lý yêu cầu':'Xem yêu cầu'}</button>
    </li>)}</ol>
    {!loading&&!visible.length&&<p>Không có yêu cầu phù hợp trong các yêu cầu đã tải.</p>}
    {before!==null&&<button type="button" className="button-secondary request-older" disabled={older} onClick={()=>void loadOlder()}>{older?'Đang tải…':'Xem yêu cầu cũ hơn'}</button>}
  </section>
}
