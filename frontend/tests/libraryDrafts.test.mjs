import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'
function harness(){
 const storage={}
 Object.defineProperties(storage,{getItem:{value:key=>storage[key]??null},setItem:{value:(key,value)=>{storage[key]=value}},removeItem:{value:key=>{delete storage[key]}}})
 const sandbox={exports:{},sessionStorage:storage}
 const source=readFileSync(new URL('../src/components/chat/drafts.ts',import.meta.url),'utf8')
 vm.runInNewContext(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,sandbox)
 return sandbox.exports
}
test('initial unauthenticated reload keeps library and role-form drafts, explicit logout clears them',()=>{
 const d=harness(),pack=d.draftKey('anonymous','role-library','library:new:new'),form=d.draftKey('anonymous','library:new:new','role-editor:new'),chat=d.draftKey('old-user','room','chat')
 d.writeDraft(pack,'pack');d.writeDraft(form,'form');d.writeDraft(chat,'private')
 d.clearChatDrafts(true);assert.equal(d.readDraft(pack),'pack');assert.equal(d.readDraft(form),'form');assert.equal(d.readDraft(chat),'')
 d.clearChatDrafts();assert.equal(d.readDraft(pack),'');assert.equal(d.readDraft(form),'')
})
test('verified identity adopts pre-session drafts without overwriting another private new-set draft',()=>{
 const d=harness(),key=(owner,scope)=>d.draftKey(owner,'role-library',scope)
 d.writeDraft(key('anonymous','library:new:new'),'pre-session');d.writeDraft(key('u','library:new:new'),'private')
 d.adoptAnonymousLibraryDrafts('u')
 assert.equal(d.readDraft(key('u','library:new:new')),'private');assert.equal(d.readDraft(key('u','library:new:recovered')),'pre-session')
 assert.equal(d.readDraft(key('anonymous','library:new:new')),'');assert.equal(d.readDraft(key('someone-else','library:new:recovered')),'')
})
test('a verified new identity never adopts a personal saved-set draft from an anonymous scope',()=>{
 const d=harness(),old=d.draftKey('anonymous','role-library','library:saved:old-id')
 d.writeDraft(old,'private-old-data');d.adoptAnonymousLibraryDrafts('new-user')
 assert.equal(d.readDraft(d.draftKey('new-user','role-library','library:saved:old-id')),'')
 assert.equal(d.readDraft(old),'')
})
