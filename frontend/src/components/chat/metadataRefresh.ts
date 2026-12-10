import type { RoomSignal } from '../../roomRealtime'
import policy from './metadataPolicy.json'

export const METADATA_BATCH_MS=policy.batchWindowMs

export type MetadataScope='snapshot'|'reads'
export type ReadResultTicket={readonly epoch:number;readonly version:number}
export type MetadataKnowledge={
  channels:readonly {id:string;kind:string}[]
  context:{policy:{slow_mode_seconds:number}}
}
type Options<S,R>={
  snapshot:(signal:AbortSignal)=>Promise<S>
  reads:(signal:AbortSignal)=>Promise<R>
  acceptSnapshot:(value:S)=>void
  acceptReads:(value:R)=>void
  invalidate:(reset:boolean)=>void
  failed:(cause:unknown)=>void
}

export function metadataSignal(signal:RoomSignal,knowledge?:MetadataKnowledge|null):{scope:MetadataScope;urgent:boolean;reset:boolean}|null {
  if(signal.resync)return {scope:'snapshot',urgent:true,reset:true}
  const permission=signal.scopes.some(scope=>scope==='room'||scope==='roles')
  if(permission||signal.scopes.includes('channels')){
    const rule=policy.readStateOnly,scopes=new Set(signal.scopes)
    const known=new Map(knowledge?.channels.map(channel=>[channel.id,channel.kind])??[])
    // DM may enable reply-only roles, and slow mode changes the composer timer.
    // Only known ordinary channels with stable permissions can patch badges.
    const reads=!permission&&scopes.size===rule.scopes.length&&rule.scopes.every(scope=>scopes.has(scope))
      &&knowledge?.context.policy.slow_mode_seconds===rule.slowModeSeconds&&signal.channelIds.length>0
      &&signal.channelIds.every(id=>rule.knownChannelKinds.includes(known.get(id)??''))
    return {scope:reads?'reads':'snapshot',urgent:permission||!signal.channelIds.length,reset:false}
  }
  return null
}

/** One bounded batch per identity; urgent authority changes invalidate old work. */
export class MetadataRefresh<S,R> {
  private active=true
  private version=0
  private epoch=0
  private pending:MetadataScope|null=null
  private timer:ReturnType<typeof setTimeout>|null=null
  private flight:{controller:AbortController;epoch:number;scope:MetadataScope;readRevision:number}|null=null
  private readRevision=0
  private readTickets=new Map<ReadResultTicket,{blocked:boolean;eligible:boolean}>()
  private waiters:{version:number;resolve:()=>void}[]=[]
  constructor(private options:Options<S,R>){}
  captureReadResult():ReadResultTicket|null {
    if(!this.active)return null
    const overlap=this.readTickets.size>0
    if(overlap)for(const entry of this.readTickets.values())entry.blocked=true
    const ticket={epoch:this.epoch,version:this.version}
    this.readTickets.set(ticket,{blocked:overlap,eligible:this.pending!=='snapshot'&&this.flight?.scope!=='snapshot'})
    return ticket
  }
  settleReadResult(ticket:ReadResultTicket|null,value?:R):boolean {
    if(!ticket)return false
    const entry=this.readTickets.get(ticket)
    this.readTickets.delete(ticket)
    if(!this.active||!entry||!entry.eligible||entry.blocked||ticket.epoch!==this.epoch
      ||ticket.version!==this.version||this.pending==='snapshot'||this.flight?.scope==='snapshot'||value===undefined)return false
    this.readRevision++
    this.options.acceptReads(value)
    return true
  }
  request(scope:MetadataScope='snapshot',urgent=false,reset=false):Promise<void>{
    if(!this.active)return Promise.resolve()
    const version=++this.version
    if(scope==='snapshot'||this.pending===null)this.pending=scope
    const done=new Promise<void>(resolve=>this.waiters.push({version,resolve}))
    if(urgent){
      this.epoch++;this.flight?.controller.abort();this.flight=null
      if(this.timer!==null)clearTimeout(this.timer)
      this.timer=null
      this.options.invalidate(reset)
    }
    this.schedule(urgent?0:METADATA_BATCH_MS)
    return done
  }
  private schedule(delay:number){
    if(!this.active||this.flight||this.timer!==null||!this.pending)return
    this.timer=setTimeout(()=>{this.timer=null;void this.flush()},delay)
  }
  private async flush(){
    if(!this.active||!this.pending)return
    const scope=this.pending,version=this.version
    this.pending=null
    const flight={controller:new AbortController(),epoch:this.epoch,scope,readRevision:this.readRevision}
    this.flight=flight
    try{
      if(scope==='snapshot'){
        const value=await this.options.snapshot(flight.controller.signal)
        if(this.current(flight))this.options.acceptSnapshot(value)
      }else{
        const value=await this.options.reads(flight.controller.signal)
        if(this.current(flight)&&flight.readRevision===this.readRevision)this.options.acceptReads(value)
      }
    }catch(cause){if(this.current(flight)&&(flight.scope==='snapshot'||flight.readRevision===this.readRevision))this.options.failed(cause)}
    finally{
      if(this.current(flight)){
        this.flight=null
        const ready=this.waiters.filter(waiter=>waiter.version<=version)
        this.waiters=this.waiters.filter(waiter=>waiter.version>version)
        for(const waiter of ready)waiter.resolve()
        this.schedule(METADATA_BATCH_MS)
      }
    }
  }
  private current(flight:{controller:AbortController;epoch:number}){
    return this.active&&this.flight===flight&&this.epoch===flight.epoch
  }
  stop(){
    this.active=false;this.epoch++;this.flight?.controller.abort();this.flight=null
    if(this.timer!==null)clearTimeout(this.timer)
    this.timer=null;this.pending=null;this.readTickets.clear()
    for(const waiter of this.waiters)waiter.resolve()
    this.waiters=[]
  }
}
