import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import assert from 'node:assert/strict'
import ts from 'typescript'

const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve()}
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}}
function fixture(){
 let id=0,time=0;const timers=new Map(),calls=[],snapshots=[],badges=[],invalidations=[],errors=[]
 const clock={advance:async delta=>{
  const end=time+delta
  while(true){
   const next=[...timers].sort((a,b)=>a[1].at-b[1].at).find(([,task])=>task.at<=end)
   if(!next)break
   const [key,task]=next;time=task.at;timers.delete(key);task.fn();await flush()
  }
  time=end;await flush()
 }}
 const sandbox={exports:{},AbortController,require:specifier=>{
  assert.equal(specifier,'./metadataPolicy.json')
  return {__esModule:true,default:JSON.parse(readFileSync(new URL('../src/components/chat/metadataPolicy.json',import.meta.url),'utf8'))}
 },
  setTimeout:(fn,ms)=>{const key=++id;timers.set(key,{fn,at:time+ms});return key},clearTimeout:key=>timers.delete(key)}
 vm.runInNewContext(ts.transpileModule(readFileSync(new URL('../src/components/chat/metadataRefresh.ts',import.meta.url),'utf8'),{
  compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,sandbox)
 let snapshot=async()=>({fresh:true}),reads=async()=>({unread:[]})
 const refresh=new sandbox.exports.MetadataRefresh({
  snapshot:signal=>{calls.push({scope:'snapshot',signal});return snapshot(signal)},
  reads:signal=>{calls.push({scope:'reads',signal});return reads(signal)},
  acceptSnapshot:value=>snapshots.push(value),acceptReads:value=>badges.push(value),
  invalidate:reset=>invalidations.push(reset),failed:error=>errors.push(error),
 })
 const queueSandbox={...sandbox,exports:{}}
 vm.runInNewContext(ts.transpileModule(readFileSync(new URL('../src/components/chat/readQueue.ts',import.meta.url),'utf8'),{
  compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,queueSandbox)
 const makeQueue=options=>new queueSandbox.exports.ReadQueue(options)
 return {refresh,clock,calls,snapshots,badges,invalidations,errors,makeQueue,metadataSignal:sandbox.exports.metadataSignal,
  setSnapshot:fn=>{snapshot=fn},setReads:fn=>{reads=fn}}
}

test('WS/poll/ACK coalesce into one full snapshot and all callers wait for it',async()=>{
 const f=fixture(),a=f.refresh.request('reads'),b=f.refresh.request('snapshot'),c=f.refresh.request('snapshot')
 await f.clock.advance(249);assert.equal(f.calls.length,0)
 await f.clock.advance(1);await Promise.all([a,b,c])
 assert.deepEqual(f.calls.map(c=>c.scope),['snapshot']);assert.equal(f.snapshots.length,1);f.refresh.stop()
})
test('continuous invalidations cannot extend the 250 ms batch window',async()=>{
 const f=fixture(),a=f.refresh.request('snapshot');await f.clock.advance(100)
 const b=f.refresh.request('reads');await f.clock.advance(100)
 const c=f.refresh.request('snapshot');await f.clock.advance(49);assert.equal(f.calls.length,0)
 await f.clock.advance(1);await Promise.all([a,b,c]);assert.equal(f.calls.length,1);f.refresh.stop()
})
test('ACK-only refresh patches badges without fetching permissions',async()=>{
 const f=fixture();const a=f.refresh.request('reads'),b=f.refresh.request('reads')
 await f.clock.advance(250);await Promise.all([a,b])
 assert.deepEqual(f.calls.map(c=>c.scope),['reads']);assert.equal(f.snapshots.length,0);assert.equal(f.badges.length,1);f.refresh.stop()
})
test('work arriving during a request schedules one bounded follow-up and preserves awaiters',async()=>{
 const f=fixture(),held=deferred();f.setSnapshot(()=>held.promise)
 const a=f.refresh.request('snapshot');await f.clock.advance(250)
 const b=f.refresh.request('reads'),c=f.refresh.request('reads');await f.clock.advance(500)
 assert.equal(f.calls.length,1)
 held.resolve('before-ack');await flush();await a;await f.clock.advance(250);await Promise.all([b,c])
 assert.deepEqual(f.calls.map(c=>c.scope),['snapshot','reads']);f.refresh.stop()
})
test('urgent permission/resync aborts old work immediately and late data cannot re-enable sends',async()=>{
 const f=fixture(),held=deferred();f.setSnapshot(()=>held.promise)
 const a=f.refresh.request('snapshot');await f.clock.advance(250)
 f.setSnapshot(async()=>({send:false}))
 const b=f.refresh.request('snapshot',true,true)
 assert.equal(f.calls[0].signal.aborted,true);assert.deepEqual(f.invalidations,[true])
 await f.clock.advance(0);await Promise.all([a,b]);held.resolve({send:true});await flush()
 assert.deepEqual(f.snapshots,[{send:false}]);f.refresh.stop()
})
test('urgent authority changes bypass a pending ordinary timer and settle its callers',async()=>{
 const f=fixture(),a=f.refresh.request('reads');await f.clock.advance(20)
 const b=f.refresh.request('snapshot',true)
 assert.deepEqual(f.invalidations,[false]);assert.equal(f.calls.length,0)
 await f.clock.advance(0);await Promise.all([a,b])
 assert.deepEqual(f.calls.map(call=>call.scope),['snapshot'])
 await f.clock.advance(1000);assert.equal(f.calls.length,1);f.refresh.stop()
})
test('failure fails closed and the next fallback poll can recover',async()=>{
 const f=fixture();f.setSnapshot(async()=>{throw new Error('offline')})
 f.refresh.request('snapshot');await f.clock.advance(250);assert.equal(f.errors.length,1)
 f.setSnapshot(async()=>({fresh:true}));f.refresh.request('snapshot');await f.clock.advance(250)
 assert.equal(f.snapshots.length,1);f.refresh.stop()
})
test('stop aborts previous room/identity work and settles callers without publishing late data',async()=>{
 const f=fixture(),held=deferred();f.setReads(()=>held.promise)
 const a=f.refresh.request('reads');await f.clock.advance(250);f.refresh.stop();await a
 assert.equal(f.calls[0].signal.aborted,true);held.resolve({unread:['old-room']});await flush()
 assert.equal(f.badges.length,0);await f.clock.advance(10000);assert.equal(f.calls.length,1)
})
test('authority scopes are urgent, content scopes batch, private management has no chat refresh',()=>{
 const f=fixture(),signal=(scopes,channelIds=[],resync=false)=>JSON.parse(JSON.stringify(f.metadataSignal({scopes,channelIds,resync})))
 assert.equal(signal(['management']),null)
 assert.deepEqual(signal(['channels','chat'],['own-dm']),{scope:'snapshot',urgent:false,reset:false})
 assert.deepEqual(signal(['channels']),{scope:'snapshot',urgent:true,reset:false})
 assert.deepEqual(signal(['room','channels'],['notice']),{scope:'snapshot',urgent:true,reset:false})
 assert.deepEqual(signal([],[],true),{scope:'snapshot',urgent:true,reset:true});f.refresh.stop()
})

test('known-content badge selection matches the 16 PostgreSQL-derived fallback vectors',()=>{
 const f=fixture(),vectors=JSON.parse(readFileSync(new URL('./fixtures/chat-metadata-signals.json',import.meta.url),'utf8'))
 for(const row of vectors){
  const actual=f.metadataSignal({scopes:row.scopes,channelIds:row.channel_ids,resync:row.resync},row.knowledge)
  assert.deepEqual(JSON.parse(JSON.stringify(actual)),row.expected,row.case)
 }
 f.refresh.stop()
})
test('eligible ordinary content and read ACK share a badge request at the unchanged deadline',async()=>{
 const f=fixture(),knowledge={channels:[{id:'common',kind:'common'}],context:{policy:{slow_mode_seconds:0}}}
 const choice=f.metadataSignal({scopes:['channels','chat'],channelIds:['common'],resync:false},knowledge)
 assert.equal(choice.scope,'reads')
 const a=f.refresh.request(choice.scope,choice.urgent,choice.reset)
 await f.clock.advance(100);const b=f.refresh.request('reads')
 await f.clock.advance(149);assert.equal(f.calls.length,0)
 await f.clock.advance(1);await Promise.all([a,b])
 assert.deepEqual(f.calls.map(call=>call.scope),['reads']);assert.equal(f.snapshots.length,0)
 f.refresh.stop()
})
test('permission changes supersede an in-flight badge refresh and reject its late result',async()=>{
 const f=fixture(),held=deferred();f.setReads(()=>held.promise)
 const ordinary=f.refresh.request('reads');await f.clock.advance(250)
 const authority=f.refresh.request('snapshot',true,true)
 assert.equal(f.calls[0].signal.aborted,true)
 await f.clock.advance(0);await Promise.all([ordinary,authority])
 held.resolve({unread:['previous-permission-channel']});await flush()
 assert.equal(f.badges.length,0);assert.equal(f.snapshots.length,1)
 assert.deepEqual(f.invalidations,[true]);f.refresh.stop()
})
test('missing knowledge, DM, mixed scopes, slow mode and unknown channels keep full metadata',()=>{
 const f=fixture(),knowledge={channels:[{id:'known',kind:'common'},{id:'dm',kind:'moderator_dm'}],context:{policy:{slow_mode_seconds:0}}}
 for(const [ids,scopes,info] of [
  [['known'],['channels','chat'],null],
  [['known','dm'],['channels','chat'],knowledge],
  [['known'],['channels','chat','role_requests'],knowledge],
  [['known'],['channels','chat'],{...knowledge,context:{policy:{slow_mode_seconds:2}}}],
  [['known'],['channels','chat'],{...knowledge,context:{policy:{slow_mode_seconds:false}}}],
  [['unknown'],['channels','chat'],knowledge],
 ])assert.equal(f.metadataSignal({scopes,channelIds:ids,resync:false},info).scope,'snapshot')
 assert.equal(f.metadataSignal({scopes:['management'],channelIds:[],resync:false},knowledge),null)
 f.refresh.stop()
})

test('fused ACK applies only badges without fetching or invalidating permissions',()=>{
 const f=fixture(),ticket=f.refresh.captureReadResult()
 assert.equal(f.refresh.settleReadResult(ticket,{unread:['one']}),true)
 assert.deepEqual(f.badges,[{unread:['one']}]);assert.equal(f.calls.length,0);assert.equal(f.snapshots.length,0)
 assert.equal(f.refresh.settleReadResult(ticket,{unread:['replay']}),false);f.refresh.stop()
})
test('new WS invalidation during ACK rejects its reply and retains the same deadline RPC',async()=>{
 const f=fixture(),ticket=f.refresh.captureReadResult(),done=f.refresh.request('reads')
 assert.equal(f.refresh.settleReadResult(ticket,{unread:['old']}),false)
 await f.clock.advance(249);assert.equal(f.calls.length,0)
 await f.clock.advance(1);await done;assert.equal(f.calls.length,1);f.refresh.stop()
})
test('accepted ACK never cancels a pending incoming-WS badge refresh',async()=>{
 const f=fixture(),done=f.refresh.request('reads');await f.clock.advance(100)
 const ticket=f.refresh.captureReadResult()
 assert.equal(f.refresh.settleReadResult(ticket,{unread:['fresh']}),true)
 await f.clock.advance(149);assert.equal(f.calls.length,0)
 await f.clock.advance(1);await done;assert.equal(f.calls.length,1);f.refresh.stop()
})
test('older badge GET data cannot overwrite accepted ACK state or stall future refresh',async()=>{
 const f=fixture(),held=deferred();f.setReads(()=>held.promise)
 const done=f.refresh.request('reads');await f.clock.advance(250)
 const ticket=f.refresh.captureReadResult();assert.equal(f.refresh.settleReadResult(ticket,{unread:[]}),true)
 held.resolve({unread:['already-acked']});await flush();await done
 assert.deepEqual(f.badges,[{unread:[]}])
 f.setReads(async()=>({unread:['later']}));const next=f.refresh.request('reads');await f.clock.advance(250);await next
 assert.deepEqual(f.badges,[{unread:[]},{unread:['later']}]);f.refresh.stop()
})
test('older badge GET failure cannot clear permissions after an accepted ACK',async()=>{
 const f=fixture(),held=deferred();f.setReads(()=>held.promise)
 const done=f.refresh.request('reads');await f.clock.advance(250)
 assert.equal(f.refresh.settleReadResult(f.refresh.captureReadResult(),{unread:[]}),true)
 held.reject(new Error('obsolete failure'));await flush();await done
 assert.equal(f.errors.length,0);assert.deepEqual(f.badges,[{unread:[]}]);f.refresh.stop()
})
test('pending or running full snapshots keep priority over fused badge replies',async()=>{
 for(const running of [false,true]){
  const f=fixture(),held=deferred();f.setSnapshot(()=>held.promise)
  const done=f.refresh.request('snapshot');if(running)await f.clock.advance(250)
  const ticket=f.refresh.captureReadResult();assert.equal(f.refresh.settleReadResult(ticket,{unread:['late']}),false)
  if(!running)await f.clock.advance(250)
  held.resolve({permission:'fresh'});await flush();await done
  assert.equal(f.badges.length,0);assert.equal(f.snapshots.length,1);f.refresh.stop()
 }
})
test('urgent phase/kick/resync and stopped room owners reject old ACK tickets',async()=>{
 const f=fixture(),ticket=f.refresh.captureReadResult(),done=f.refresh.request('snapshot',true,true)
 assert.equal(f.refresh.settleReadResult(ticket,{unread:['old-role']}),false)
 await f.clock.advance(0);await done;assert.equal(f.badges.length,0)
 const old=f.refresh.captureReadResult();f.refresh.stop();assert.equal(f.refresh.settleReadResult(old,{unread:['old-room']}),false)
 const g=fixture();assert.equal(g.refresh.settleReadResult(old,{unread:['foreign-owner']}),false)
 assert.equal(g.refresh.settleReadResult(g.refresh.captureReadResult(),{unread:[]}),true);g.refresh.stop()
})
test('overlapping channel ACKs both fall back instead of overwriting unseen concurrent commits',async()=>{
 const f=fixture(),a=f.refresh.captureReadResult(),b=f.refresh.captureReadResult()
 assert.equal(f.refresh.settleReadResult(b,{unread:['a']}),false)
 assert.equal(f.refresh.settleReadResult(a,{unread:['b']}),false)
 const one=f.refresh.request('reads'),two=f.refresh.request('reads');await f.clock.advance(250);await Promise.all([one,two])
 assert.equal(f.calls.length,1);assert.equal(f.badges.length,1);f.refresh.stop()
})
test('failed and missing/204 results release tickets so subsequent replies can apply',()=>{
 const f=fixture(),failed=f.refresh.captureReadResult();assert.equal(f.refresh.settleReadResult(failed),false)
 const next=f.refresh.captureReadResult();assert.equal(f.refresh.settleReadResult(next,{unread:[]}),true)
 const missing=f.refresh.captureReadResult();assert.equal(f.refresh.settleReadResult(missing),false)
 assert.equal(f.refresh.settleReadResult(f.refresh.captureReadResult(),{unread:['fresh']}),true);f.refresh.stop()
})
test('tickets captured during a snapshot still block overlapping ACKs after that snapshot finishes',async()=>{
 const f=fixture(),done=f.refresh.request('snapshot'),a=f.refresh.captureReadResult();await f.clock.advance(250);await done
 const b=f.refresh.captureReadResult();assert.equal(f.refresh.settleReadResult(b,{unread:['a']}),false)
 assert.equal(f.refresh.settleReadResult(a,{unread:['b']}),false);f.refresh.stop()
})

test('real ReadQueue outcome skips only the ACK-driven RPC when its reply applies',async()=>{
 const f=fixture(),q=f.makeQueue({send:async()=>f.refresh.settleReadResult(f.refresh.captureReadResult(),{unread:[]}),
  changed:accepted=>{if(!accepted)void f.refresh.request('reads')},visible:()=>true})
 q.push('common','chat:first');await f.clock.advance(250)
 assert.equal(f.badges.length,1);assert.equal(f.calls.length,0)
 q.push('common','chat:first');await f.clock.advance(1000);assert.equal(f.badges.length,1)
 q.stop();f.refresh.stop()
})
test('real ReadQueue 204/missing data keeps the old bounded fallback refresh',async()=>{
 const f=fixture(),q=f.makeQueue({send:async()=>f.refresh.settleReadResult(f.refresh.captureReadResult()),
  changed:accepted=>{if(!accepted)void f.refresh.request('reads')},visible:()=>true})
 q.push('common','chat:first');await f.clock.advance(250);assert.equal(f.calls.length,0)
 await f.clock.advance(249);assert.equal(f.calls.length,0)
 await f.clock.advance(1);assert.deepEqual(f.calls.map(c=>c.scope),['reads']);q.stop();f.refresh.stop()
})
test('real ReadQueue ACK does not cancel WS RPC and stale GET cannot restore its unread badge',async()=>{
 const f=fixture(),held=deferred();f.setReads(()=>held.promise)
 const done=f.refresh.request('reads'),q=f.makeQueue({send:async()=>f.refresh.settleReadResult(f.refresh.captureReadResult(),{unread:[]}),
  changed:accepted=>{if(!accepted)void f.refresh.request('reads')},visible:()=>true})
 q.push('common','chat:first');await f.clock.advance(250)
 assert.equal(f.calls.length,1);assert.deepEqual(f.badges,[{unread:[]}])
 held.resolve({unread:['already-visible']});await flush();await done;await f.clock.advance(1000)
 assert.deepEqual(f.badges,[{unread:[]}]);assert.equal(f.calls.length,1);q.stop();f.refresh.stop()
})
test('real ReadQueue late ACK cannot bypass an urgent permission snapshot',async()=>{
 const f=fixture(),held=deferred(),q=f.makeQueue({send:async()=>{const ticket=f.refresh.captureReadResult();await held.promise;return f.refresh.settleReadResult(ticket,{unread:['old']})},
  changed:accepted=>{if(!accepted)void f.refresh.request('reads')},visible:()=>true})
 q.push('common','chat:first');await f.clock.advance(250)
 const done=f.refresh.request('snapshot',true,true);await f.clock.advance(0);await done
 held.resolve();await flush();assert.equal(f.badges.length,0)
 await f.clock.advance(250);assert.deepEqual(f.calls.map(c=>c.scope),['snapshot','reads']);assert.equal(f.badges.length,1)
 q.stop();f.refresh.stop()
})
test('real per-channel ReadQueues coalesce fallback for overlapping atomic ACK replies',async()=>{
 const f=fixture(),a=deferred(),b=deferred(),q=f.makeQueue({send:async channel=>{const ticket=f.refresh.captureReadResult();await (channel==='a'?a.promise:b.promise);return f.refresh.settleReadResult(ticket,{unread:[channel==='a'?'b':'a']})},
  changed:accepted=>{if(!accepted)void f.refresh.request('reads')},visible:()=>true})
 q.push('a','chat:a');q.push('b','chat:b');await f.clock.advance(250)
 b.resolve();await flush();a.resolve();await flush();assert.equal(f.badges.length,0)
 await f.clock.advance(250);assert.equal(f.calls.length,1);assert.equal(f.badges.length,1);q.stop();f.refresh.stop()
})
test('real queue and owner disposal abort old ACK without late patch or fallback',async()=>{
 const f=fixture(),held=deferred();let signal
 const q=f.makeQueue({send:async(_channel,_item,s)=>{signal=s;const ticket=f.refresh.captureReadResult();await held.promise;return f.refresh.settleReadResult(ticket,{unread:['old-owner']})},
  changed:accepted=>{if(!accepted)void f.refresh.request('reads')},visible:()=>true})
 q.push('common','chat:first');await f.clock.advance(250);q.stop();f.refresh.stop();assert.equal(signal.aborted,true)
 held.resolve();await flush();await f.clock.advance(1000);assert.equal(f.badges.length,0);assert.equal(f.calls.length,0)
})
