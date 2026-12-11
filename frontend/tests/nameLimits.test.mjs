import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'

const source=readFileSync(new URL('../src/nameLimits.ts',import.meta.url),'utf8')
const sandbox={exports:{}}
vm.runInNewContext(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,sandbox)
const {limitName,nameLength,ROOM_NAME_MAX,DISPLAY_NAME_MAX}=sandbox.exports
test('room and player names cap at twenty without splitting surrogate pairs',()=>{
 for(const maximum of [ROOM_NAME_MAX,DISPLAY_NAME_MAX]){
  assert.equal(maximum,20)
  assert.equal(limitName('W'.repeat(21),maximum),'W'.repeat(20))
  assert.equal(limitName('🌙'.repeat(21),maximum),'🌙'.repeat(20))
  assert.equal(nameLength('🌙'.repeat(20)),20)
 }
})
test('Vietnamese combining marks normalize before counting and clipping',()=>{
 assert.equal(nameLength('A\u0301'.repeat(20)),20)
 assert.equal(limitName('A\u0301'.repeat(21),20),'Á'.repeat(20))
})
