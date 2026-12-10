import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, ApiError, jsonBody, type ChannelCatalog, type ChannelReadState, type ChannelSnapshot, type ChatContext, type Room } from '../../api'
import type { ConnectionState, RoomSignal } from '../../roomRealtime'
import { MetadataRefresh, metadataSignal } from './metadataRefresh'
import { ReadQueue } from './readQueue'
import { chatIsVisible } from './visibleRead'
import policy from './metadataPolicy.json'

type Live = {state:ConnectionState;subscribe:(callback:(signal:RoomSignal)=>void)=>()=>void}
type SharedChannels = Live & { markRead:(channel:string,item:string,receipt?:string|null)=>void;catalog: ChannelCatalog | null; context: ChatContext | null; error: string; refresh: () => Promise<void> }
const ChannelContext = createContext<SharedChannels | null>(null)
type MetadataState={scope:string;catalog:ChannelCatalog|null;context:ChatContext|null;error:string}

export function useChannelCatalog(room: Room, userId: string, realtime:Live): SharedChannels {
  const scope=JSON.stringify([room.id,userId])
  const [state, setState] = useState<MetadataState>({scope,catalog:null,context:null,error:''})
  const owner=useRef<{scope:string;refresh:MetadataRefresh<ChannelSnapshot,ChannelReadState>;reads:ReadQueue<boolean>;metadata:()=>ChannelSnapshot|null}|null>(null)
  useEffect(()=>{
    let active=true
    let metadata:ChannelSnapshot|null=null
    const blank={scope,catalog:null,context:null,error:''}
    setState(blank)
    const refresh=new MetadataRefresh<ChannelSnapshot,ChannelReadState>({
      snapshot:signal=>api(`/api/v2/rooms/${room.id}/channels/snapshot`,{signal}),
      reads:signal=>api(`/api/v2/rooms/${room.id}/channels/read-state`,{signal}),
      acceptSnapshot:value=>{if(active){metadata=value;setState({scope,catalog:{channels:value.channels},context:value.context,error:''})}},
      acceptReads:value=>{
        if(!active)return
        const unread=new Set(value.unread_channel_ids)
        setState(current=>current.scope!==scope||!current.catalog?current:{...current,
          catalog:{channels:current.catalog.channels.map(channel=>({...channel,unread:unread.has(channel.id)}))}})
      },
      invalidate:reset=>{
        if(!active)return
        metadata=null
        // Permission invalidations disable writes immediately. Keep readable
        // channel identities during a phase change so timeline sync stays independent.
        setState(current=>reset||current.scope!==scope?blank:{...current,context:null,
          catalog:current.catalog?{channels:current.catalog.channels.map(channel=>({...channel,
            capabilities:{...channel.capabilities,send:false,react:false,submit_request:false},
            readonly_reason:'Đang cập nhật quyền kênh…'}))}:null})
      },
      failed:cause=>{if(active){metadata=null;setState(current=>{
        const error=cause instanceof Error?cause.message:'Không tải được quyền kênh.'
        if(cause instanceof ApiError&&[401,403,404].includes(cause.status))return {...blank,error}
        // Keep already-authorized identities/history during a transport failure;
        // writes remain disabled until a fresh permission snapshot succeeds.
        return {...current,context:null,error,catalog:current.catalog?{channels:current.catalog.channels.map(channel=>({...channel,
          capabilities:{...channel.capabilities,send:false,react:false,submit_request:false},readonly_reason:'Chưa cập nhật được quyền kênh. Hãy thử lại.'}))}:null}
      })}},
    })
    const reads=new ReadQueue<boolean>({
      send:async(channel,item,signal)=>{
        const [id,receipt]=item.split('@')
        const ticket=refresh.captureReadResult()
        try{
          const reply=await api<ChannelReadState|void>(`/api/v2/rooms/${room.id}/channels/${channel}/read${policy.ackReadStateReply?'?include_read_state=true':''}`,{
            method:'POST',body:jsonBody({visible_item_id:id,...(receipt?{read_receipt:receipt}:{})}),signal,
          })
          return refresh.settleReadResult(ticket,active&&metadata&&reply?reply:undefined)
        }catch(cause){
          refresh.settleReadResult(ticket)
          if(!(cause instanceof ApiError&&[401,403,404,409].includes(cause.status)))throw cause
          if([401,403].includes(cause.status))void refresh.request('snapshot',true,true)
          return false
        }
      },
      changed:accepted=>{if(!accepted)void refresh.request('reads')},visible:chatIsVisible,
    })
    const next={scope,refresh,reads,metadata:()=>metadata};owner.current=next
    void refresh.request('snapshot',true,true)
    const timer=window.setInterval(()=>void refresh.request('snapshot'),6000)
    return()=>{active=false;window.clearInterval(timer);reads.stop();refresh.stop();if(owner.current===next)owner.current=null}
  },[room.id,userId,scope])
  const markRead=useCallback((channel:string,item:string,receipt?:string|null)=>{
    if(owner.current?.scope===scope)owner.current.reads.push(channel,receipt?`${item}@${receipt}`:item)
  },[scope])
  const refresh=useCallback(()=>owner.current?.scope===scope?owner.current.refresh.request('snapshot'):Promise.resolve(),[scope])
  // Room.version also advances on host-only notes. Only public state/roster
  // changes invalidate chat permissions here; other changes arrive via scopes.
  const roomState=JSON.stringify([scope,room.status,room.phase_type,room.round_number,room.is_paused,
    room.members.map(member=>[member.user_id,member.display_name])])
  const previousState=useRef(roomState)
  useEffect(()=>{
    if(previousState.current!==roomState){
      previousState.current=roomState
      if(owner.current?.scope===scope)void owner.current.refresh.request('snapshot',true)
    }
  },[roomState,scope])
  useEffect(()=>realtime.subscribe(signal=>{
    const dirty=metadataSignal(signal,owner.current?.scope===scope?owner.current.metadata():null)
    if(dirty&&owner.current?.scope===scope)void owner.current.refresh.request(dirty.scope,dirty.urgent,dirty.reset)
  }),[realtime.subscribe,scope])
  return {...(state.scope===scope?state:{catalog:null,context:null,error:''}),...realtime,refresh,markRead}
}

export function ChannelProvider({value,children}:{value:SharedChannels;children:ReactNode}) {
  return <ChannelContext.Provider value={value}>{children}</ChannelContext.Provider>
}
export function useRoomChannels(): SharedChannels {
  const value=useContext(ChannelContext)
  if(!value)throw new Error('Chat requires a room channel provider')
  return value
}
