import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'
const source=readFileSync(new URL('../src/transcriptPresentation.ts',import.meta.url),'utf8')
const sandbox={exports:{}}
vm.runInNewContext(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,sandbox)
const {eventTitle,summary,groupEvents}=sandbox.exports
const info={members:{a:'Mai'},roles:{r:'Tiên Tri'}}
const row=(id,kind='chat.sent',payload={},related_event_ids=[])=>({id,kind,payload,related_event_ids,client_request_id:null,before:null,after:null})

test('human summaries distinguish revisions and quantity changes without inventing prior data',()=>{
 assert.equal(summary(row('1','role.quantity_updated',{name:'Tiên Tri',previous:1,quantity:2}),info),'Tiên Tri: 1 → 2 bản')
 const edit=row('2','content.note_revision_decided',{request:{action:'edit'},previous_text:'Cũ',new_text:'Mới'})
 assert.equal(eventTitle(edit),'Sửa ghi chú');assert.equal(summary(edit,info),'Cũ → Mới')
 const deletion=row('3','content.revision_decided',{request:{action:'delete'},previous_text:'Nội dung gốc'})
 assert.equal(eventTitle(deletion),'Xóa nội dung');assert.equal(summary(deletion,info),'Đã xóa: Nội dung gốc')
 const role=row('4','role.updated',{name:'Tiên Tri',previous:{name:'Tiên Tri',seer_result:'Làng'},current:{name:'Tiên Tri',seer_result:'Sói'}})
 assert.match(summary(role,info),/Tiên tri soi ra: Làng → Sói/)
 const legacy=row('5','role.updated',{name:'Tiên Tri',seer_result:'Làng'})
 assert.ok(!summary(legacy,info).includes('→'))
})

test('grouping joins explicit contiguous relations, preserves every ID and original order',()=>{
 const events=[row('a','content.revision_decided',{},['b']),row('b','chat.revised'),row('c'),row('d','chat.sent',{},['a'])]
 const groups=groupEvents(events)
 assert.deepEqual(JSON.parse(JSON.stringify(groups.map(group=>group.map(item=>item.id)))),[['a','b'],['c'],['d']])
 assert.deepEqual(Array.from(groups.flat()),events)
 assert.equal(eventTitle(row('x','future.private_event')),'Sự kiện trong ván')
})
