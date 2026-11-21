import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'
const source=readFileSync(new URL('../src/components/management/requestQueue.ts',import.meta.url),'utf8')
const js=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
const sandbox={exports:{}};vm.runInNewContext(js,sandbox)
const {mergeRequests,filterRequests}=sandbox.exports
const item=(id,sequence,status='pending',updated_sequence=sequence)=>({id,sequence,status,updated_sequence,sender_name:'Đặng Minh',role_name:'Tiên Tri',text:'Soi người ghế 2'})
test('late history pages cannot undo a newer review or withdrawn request',()=>{
 const latest=item('a',3,'accepted',12),older=item('a',3,'pending',3)
 const result=mergeRequests([latest],[older,item('b',2,'withdrawn',9)])
 assert.deepEqual(Array.from(result,row=>[row.id,row.status]),[['b','withdrawn'],['a','accepted']])
 assert.equal(mergeRequests(result,[item('b',2,'rejected',15)])[0].status,'rejected')
})
test('filters combine accents, role/content and status while keeping active work first',()=>{
 const rows=[item('a',1),item('b',2,'in_review'),item('c',3,'accepted'),{...item('d',4),sender_name:'Bình',role_name:'Sói',text:'Khác'}]
 assert.deepEqual(Array.from(filterRequests(rows,'open','dang'),row=>row.id),['b','a'])
 assert.deepEqual(Array.from(filterRequests(rows,'accepted','tien tri'),row=>row.id),['c'])
 assert.deepEqual(Array.from(filterRequests(rows,'all','Soi nguoi'),row=>row.id),['b','a','c'])
 assert.equal(filterRequests(rows,'rejected','').length,0)
})
