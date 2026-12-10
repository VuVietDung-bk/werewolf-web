import policy from './metadataPolicy.json'

const READ_BATCH_MS=policy.readWindowMs

type Entry={item:string;acknowledged:string|null;recent:Set<string>;timer:ReturnType<typeof setTimeout>|null;running:boolean;request:AbortController|null}
type Options<T>={send:(channel:string,item:string,signal:AbortSignal)=>Promise<T>;changed:(value:T)=>void;visible:()=>boolean}

/** Coalesce visible checkpoints; the server orders them, never the client UUIDs. */
export class ReadQueue<T=void> {
  private active=true
  private entries=new Map<string,Entry>()
  constructor(private options:Options<T>){}
  push(channel:string,item:string){
    if(!this.active)return
    let entry=this.entries.get(channel)
    if(!entry){entry={item,acknowledged:null,recent:new Set(),timer:null,running:false,request:null};this.entries.set(channel,entry)}
    if(entry.recent.has(item))return
    entry.item=item
    if(entry.acknowledged!==item&&!entry.timer&&!entry.running)this.schedule(channel,entry,READ_BATCH_MS)
  }
  private schedule(channel:string,entry:Entry,delay:number){
    entry.timer=setTimeout(()=>{entry.timer=null;void this.flush(channel,entry)},delay)
  }
  private async flush(channel:string,entry:Entry){
    if(!this.active||!this.options.visible())return
    const item=entry.item,request=new AbortController()
    entry.running=true;entry.request=request
    let failed=false
    try{
      const value=await this.options.send(channel,item,request.signal)
      if(!this.active)return
      entry.acknowledged=item;entry.recent.add(item)
      if(entry.recent.size>128)entry.recent.delete(entry.recent.values().next().value!)
      this.options.changed(value)
    }catch{failed=true}finally{
      entry.running=false;entry.request=null
      if(this.active&&entry.acknowledged!==entry.item)this.schedule(channel,entry,failed?3000:READ_BATCH_MS)
    }
  }
  stop(){
    this.active=false
    for(const entry of this.entries.values()){if(entry.timer)clearTimeout(entry.timer);entry.request?.abort()}
    this.entries.clear()
  }
}
