import { ROOM_NAME_MAX, nameLength, limitName } from '../../nameLimits'
import { useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type Room } from '../../api'
import { useRequestIds } from '../../useRequestIds'
import ManagementDialog from './ManagementDialog'

export default function RoomSettingsDialog({room,onClose,onChanged}:{room:Room;onClose:()=>void;onChanged:()=>Promise<void>}){
  const [name,setName]=useState(room.name),[seats,setSeats]=useState(String(room.seat_limit)),[registration,setRegistration]=useState(room.status==='open')
  const [version,setVersion]=useState(room.settings_version??null),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const pending=useRef(false),requestIdFor=useRequestIds()
  async function reload(){
    if(busy)return
    setBusy(true);setError('')
    try{const next=await api<Room>(`/api/rooms/${room.id}`);setName(next.name);setSeats(String(next.seat_limit));setRegistration(next.status==='open');setVersion(next.settings_version??null)}
    catch(cause){setError(cause instanceof Error?cause.message:'Không tải được cài đặt.')}
    finally{setBusy(false)}
  }
  async function save(event:FormEvent){
    event.preventDefault();if(pending.current||!name.trim())return
    if(name!==room.name&&nameLength(name.trim())>ROOM_NAME_MAX){setError(`Tên phòng tối đa ${ROOM_NAME_MAX} ký tự.`);return}
    const count=Number(seats);if(!Number.isInteger(count)||count<2||count>30){setError('Số ghế phải từ 2 đến 30.');return}
    pending.current=true;setBusy(true);setError('')
    const body={...(name===room.name?{}:{name:name.trim()}),seat_limit:count,registration_open:registration,expected_settings_version:version}
    const request=requestIdFor({room_id:room.id,settings:body})
    try{await api(`/api/rooms/${room.id}/settings`,{method:'PATCH',body:jsonBody({...body,client_request_id:request.id})});request.acknowledge();await onChanged();onClose()}
    catch(cause){setError(cause instanceof Error?cause.message:'Không lưu được phòng; nháp vẫn được giữ lại.')}
    finally{pending.current=false;setBusy(false)}
  }
  return <ManagementDialog title="Cài đặt phòng" id="room-settings-title" busy={busy} onClose={onClose}>
    <form onSubmit={event=>void save(event)}><div className="management-dialog-body stack-form">
      <div className="settings-name-heading"><label htmlFor="settings-name">Tên phòng</label><small aria-hidden="true">{nameLength(name)}/{ROOM_NAME_MAX}</small></div><input id="settings-name" aria-describedby="settings-name-limit" value={name} maxLength={ROOM_NAME_MAX * 2} required disabled={busy} onChange={event=>setName(limitName(event.target.value, ROOM_NAME_MAX))}/>
      <small id="settings-name-limit">{nameLength(room.name)>ROOM_NAME_MAX?`Tên cũ được giữ nguyên nếu không sửa. Tên mới tối đa ${ROOM_NAME_MAX} ký tự.`:`Tối đa ${ROOM_NAME_MAX} ký tự.`}</small><label htmlFor="settings-seats">Số ghế</label><input id="settings-seats" type="number" min={2} max={30} required value={seats} disabled={busy} onChange={event=>setSeats(event.target.value)}/>
      <label className="consent"><input type="checkbox" checked={registration} disabled={busy} onChange={event=>setRegistration(event.target.checked)}/>Tiếp tục nhận người chơi</label>
      {error&&<p className="form-message" role="alert">{error}</p>}
      <button type="button" disabled={busy} onClick={()=>void reload()}>Tải cài đặt mới</button>
    </div><footer><button type="button" disabled={busy} onClick={onClose}>Hủy</button><button disabled={busy||!name.trim()||!['open','closed'].includes(room.status)}>Lưu cài đặt</button></footer></form>
  </ManagementDialog>
}
