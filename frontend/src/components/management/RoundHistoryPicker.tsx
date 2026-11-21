import type { Room, RoomSummary } from '../../api'
import type { View } from '../../roomNavigation'
import { accessibleSeries } from '../../roomSeries'
import './lifecycle.css'

export default function RoundHistoryPicker({room,rooms,busy,onSelect}:{room:Room;rooms:RoomSummary[];busy:boolean;onSelect:(id:string,view?:View)=>void}){
  const series=accessibleSeries(room,rooms)
  if(series.length<2)return null
  return <label className="round-history-picker">Ván đang xem<select aria-label="Ván đang xem" value={room.id} disabled={busy} onChange={event=>{
    const next=series.find(item=>item.id===event.target.value)
    if(next)onSelect(next.id,next.status==='finished'?'transcript':'chat')
  }}>{series.map((item,index)=><option key={item.id} value={item.id}>Ván {index+1} · {item.status==='finished'?'Đã kết thúc':'Ván hiện tại'}</option>)}</select></label>
}
