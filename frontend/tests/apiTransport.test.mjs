import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'
const source=readFileSync(new URL('../src/api.ts',import.meta.url),'utf8')
const compiled=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
const flush=async()=>{for(let n=0;n<10;n++)await Promise.resolve()}
function setup(handler){
 const timers=new Map();let time=0,serial=0
 const clock={set(callback,delay){const id=++serial;timers.set(id,{callback,at:time+delay});return id},clear:id=>timers.delete(id),
  async advance(delta){time+=delta;for(const [id,item] of [...timers])if(item.at<=time){timers.delete(id);item.callback()}await flush()}}
 const calls=[]
 const sandbox={exports:{},Headers,Blob,AbortController,window:{setTimeout:clock.set,clearTimeout:clock.clear},fetch:(path,options)=>{calls.push({path,options});return handler(path,options)}}
 vm.runInNewContext(compiled,sandbox)
 return {...sandbox.exports,calls,clock,timers}
}
const stalled=(_path,options)=>new Promise((resolve,reject)=>{options.signal.addEventListener('abort',()=>reject(options.signal.reason),{once:true});if(options.signal.aborted)reject(options.signal.reason)})

test('ambiguous write times out once; no automatic replay and callback is cleaned',async()=>{
 const f=setup(stalled),pending=f.api('/write',{method:'POST',body:'{}'})
 const failed=assert.rejects(pending,error=>error.message.includes('15 giây')&&error.message.includes('có thể đã được ghi'))
 await f.clock.advance(15000);await failed
 assert.equal(f.calls.length,1);assert.equal(f.timers.size,0)
})

test('read deadline covers the response body, while caller cancellation stays an abort',async()=>{
 const f=setup(async(path,options)=>({ok:true,status:200,json:()=>stalled(path,options)}))
 const pending=f.api('/read');await flush()
 const failed=assert.rejects(pending,error=>error.message.includes('Chưa tải được dữ liệu')&&!error.message.includes('có thể đã được ghi'))
 await f.clock.advance(15000);await failed;assert.equal(f.timers.size,0)
 const controller=new AbortController(),cancelled=f.api('/read',{signal:controller.signal});await flush()
 const aborted=assert.rejects(cancelled,error=>error.name==='AbortError');controller.abort();await aborted
 assert.equal(f.timers.size,0)
})

test('uploads have room for a slow transfer; successful response and HTTP authority errors preserve their contracts',async()=>{
 let complete
 const f=setup((_path,options)=>new Promise(resolve=>{complete=resolve;options.signal.addEventListener('abort',()=>{}, {once:true})}))
 const uploading=f.api('/upload',{method:'POST',body:new Blob(['image'])})
 await f.clock.advance(20000);assert.equal(f.calls[0].options.signal.aborted,false)
 complete({ok:true,status:200,json:async()=>({id:'saved'})});assert.equal((await uploading).id,'saved');assert.equal(f.timers.size,0)
 const denied=setup(async()=>({ok:false,status:403,json:async()=>({detail:{message:'Không có quyền',code:'access_denied'}})}))
 await assert.rejects(denied.api('/private'),error=>error instanceof denied.ApiError&&error.status===403&&error.code==='access_denied')
 assert.equal(denied.timers.size,0)
})
