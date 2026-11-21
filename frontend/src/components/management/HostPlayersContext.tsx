import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, type PlayerBoardItem, type Role, type RoleCatalog, type Room, type ScheduledAnnouncement } from '../../api'
import { useRoomSignal } from '../RoomRealtime'

type Board = { players:PlayerBoardItem[]|null; roles:Role[]; scheduled:ScheduledAnnouncement[]; error:string }
type Shared = Board & { room:Room; refresh:()=>Promise<void>; openPlayer:(id:string,onReturn?:()=>void)=>void }
const Context=createContext<Shared|null>(null)
export function HostPlayersProvider({room,enabled,openPlayer,children}:{room:Room;enabled:boolean;openPlayer:(id:string,onReturn?:()=>void)=>void;children:ReactNode}){
  const [data,setData]=useState<Board>({players:null,roles:[],scheduled:[],error:''})
  const refreshRef=useRef<()=>Promise<void>>(async()=>{})
  const signal=useRoomSignal(['management','roles','role_requests','announcements'])
  const allowed=room.is_host&&['playing','finished'].includes(room.status)&&enabled
  useEffect(()=>{
    let active=true,fetching=false,again=false
    setData({players:null,roles:[],scheduled:[],error:''})
    if(!allowed){refreshRef.current=async()=>{};return}
    async function refresh(){
      if(fetching){again=true;return}
      fetching=true
      try{
        const [players,scheduled,catalog]=await Promise.all([
          api<PlayerBoardItem[]>(`/api/rooms/${room.id}/game/players`),
          api<ScheduledAnnouncement[]>(`/api/rooms/${room.id}/game/events/scheduled`),
          api<RoleCatalog>(`/api/rooms/${room.id}/role-catalog`),
        ])
        if(active)setData({players,scheduled,roles:catalog.roles,error:''})
      }catch(cause){
        if(active)setData({players:null,roles:[],scheduled:[],error:cause instanceof Error?cause.message:'Không tải được bảng người chơi.'})
      }finally{fetching=false;if(active&&again){again=false;await refresh()}}
    }
    refreshRef.current=refresh;void refresh()
    const timer=window.setInterval(()=>void refresh(),5000)
    return()=>{active=false;window.clearInterval(timer);refreshRef.current=async()=>{}}
  },[room.id,room.is_host,room.status,allowed])
  const refresh=useCallback(()=>refreshRef.current(),[])
  useEffect(()=>{if(allowed)void refresh()},[room.version,signal,allowed,refresh])
  return <Context.Provider value={{...data,room,refresh,openPlayer}}>{children}</Context.Provider>
}
export function useHostPlayers(){const value=useContext(Context);if(!value)throw new Error('Host player actions require the room provider');return value}
