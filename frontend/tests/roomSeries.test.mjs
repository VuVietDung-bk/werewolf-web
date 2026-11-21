import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import ts from 'typescript'
const source=readFileSync(new URL('../src/roomSeries.ts',import.meta.url),'utf8')
const js=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
const sandbox={exports:{}};vm.runInNewContext(js,sandbox)
const {groupRoomSeries,latestAccessibleSuccessor,accessibleSeries,canLeaveRoom}=sandbox.exports
const room=(id,next_room_id=null,status='finished')=>({id,next_room_id,status})
test('a three-round lobby has one card and a chronological picker from every round',()=>{
 const a=room('a','b'),b=room('b','c'),c=room('c',null,'open'),rooms=[c,b,a]
 const groups=groupRoomSeries(rooms)
 assert.equal(groups.length,1);assert.equal(groups[0].latest.id,'c')
 for(const current of rooms)assert.deepEqual(Array.from(accessibleSeries(current,rooms),item=>item.id),['a','b','c'])
 assert.equal(latestAccessibleSuccessor(a,rooms).id,'c')
})
test('inaccessible successors never become enterable and unrelated active rooms stay separate',()=>{
 const a=room('a','missing'),other=room('other',null,'playing')
 assert.equal(latestAccessibleSuccessor(a,[a,other]),null)
 assert.deepEqual(Array.from(accessibleSeries(a,[a,other]),item=>item.id),['a'])
 assert.equal(groupRoomSeries([other,a]).length,2)
})
test('successor traversal terminates even for a damaged cyclic link',()=>{
 const a=room('a','b'),b=room('b','a')
 assert.equal(latestAccessibleSuccessor(a,[a,b]).id,'b')
})
test('self-leave is available only before role preparation or after game end',()=>{
 for(const status of ['open','closed','finished'])assert.equal(canLeaveRoom(status),true)
 for(const status of ['drafting','assigned','playing','cancelled'])assert.equal(canLeaveRoom(status),false)
})
