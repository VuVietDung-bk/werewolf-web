import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import {randomUUID} from 'node:crypto'
import test from 'node:test'
import ts from 'typescript'
const source=readFileSync(new URL('../src/useRequestIds.ts',import.meta.url),'utf8')
const javascript=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
function storage(){const data={};return{data,getItem:k=>data[k]??null,setItem:(k,v)=>{data[k]=v},removeItem:k=>{delete data[k]}}}
function load(sessionStorage){const context={exports:{},sessionStorage,crypto:{randomUUID}};vm.runInNewContext(javascript,context);return context.exports}
test('pending IDs survive reload for multiple large private role documents without storing their bodies',()=>{
 const session=storage(),first=load(session),commands=Array.from({length:4},(_,index)=>({owner:'owner',saveSet:index,document:'private-role-description-'+String(index).repeat(700000)}))
 const ids=commands.map(command=>first.useRequestIds()(command).id)
 assert.ok(Object.values(session.data).join('').length<4000)
 assert.ok(!Object.values(session.data).join('').includes('private-role-description'))
 const reloaded=load(session)
 assert.deepEqual(commands.map(command=>reloaded.useRequestIds()(command).id),ids)
 reloaded.acknowledgeRequestId(ids[0]);assert.notEqual(load(session).useRequestIds()(commands[0]).id,ids[0])
 reloaded.clearPendingRequests();assert.equal(Object.keys(session.data).length,0)
})
