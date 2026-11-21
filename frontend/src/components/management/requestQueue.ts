import type { RoleRequest } from '../../api'

export function mergeRequests(previous:RoleRequest[],next:RoleRequest[]):RoleRequest[]{
  const byId=new Map(previous.map(item=>[item.id,item]))
  for(const item of next){
    const old=byId.get(item.id)
    if(!old||item.updated_sequence>=old.updated_sequence)byId.set(item.id,item)
  }
  return [...byId.values()].sort((a,b)=>a.sequence-b.sequence)
}
const fold=(text:string)=>text.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d').replace(/Đ/g,'D').toLowerCase()
export function filterRequests(items:RoleRequest[],status:string,search:string){
  const query=fold(search.trim())
  return items.filter(item=>(status==='all'||status==='open'?status==='all'||['pending','in_review'].includes(item.status):item.status===status)
    &&(!query||fold(`${item.sender_name} ${item.role_name} ${item.text}`).includes(query)))
    .sort((a,b)=>Number(['pending','in_review'].includes(b.status))-Number(['pending','in_review'].includes(a.status))||b.sequence-a.sequence)
}
