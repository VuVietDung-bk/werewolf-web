import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'
const source=readFileSync(new URL('../src/components/library/RoleDiff.tsx',import.meta.url),'utf8')
const sandbox={exports:{},require:()=>({}),}
vm.runInNewContext(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText,sandbox)
const compare=sandbox.exports.compareRoles
const base={key:'seer',name:'Tiên Tri',description:'Luật cũ',faction_label:'Làng',seer_result:'Thiện',team_chat_label:null,quantity:1,role_kind:'active',request_phases:['night'],request_when_dead:false,host_contact:{can_initiate:true,initiate_phases:['night'],reply_allowed:true,when_dead:false},icon_key:'seer',icon_id:null}
test('replacement diff identifies permission, quantity, rule and role additions/removals without merging',()=>{
 const next={...base,description:'Luật mới',quantity:2,host_contact:{...base.host_contact,when_dead:true}}
 const diff=compare([base,{...base,key:'remove',name:'Bỏ'}],[next,{...base,key:'new',name:'Mới'}],'key')
 assert.equal(diff.added.length,1);assert.equal(diff.removed.length,1);assert.equal(diff.changed.length,1)
 assert.deepEqual(Array.from(diff.changed[0].changes,c=>c.path),['description','quantity','host_contact.when_dead'])
 assert.equal(base.quantity,1)
})
test('room comparison uses canonical names; add mode preserves existing roles and never silently sums quantities',()=>{
 assert.equal(compare([{...base,name:'Tie\u0302n Tri'}],[base],'name').added.length,0)
 const diff=compare([base],[{...base,quantity:3}],'name','add')
 assert.equal(diff.added.length,1);assert.equal(diff.changed.length,0);assert.equal(diff.removed.length,0);assert.equal(base.quantity,1)
})
