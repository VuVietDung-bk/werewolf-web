const PREFIX = 'ma-soi-draft-v1:'
const memory = new Map<string, string>()
export const draftKey = (user: string, room: string, scope: string) => `${PREFIX}${user}:${room}:${scope}`
export function readDraft(key: string): string {
  try { return sessionStorage.getItem(key) ?? memory.get(key) ?? '' } catch { return memory.get(key) ?? '' }
}
export function writeDraft(key: string, text: string) {
  memory.set(key, text)
  try { if (text) sessionStorage.setItem(key, text); else sessionStorage.removeItem(key) } catch { /* retain in this page session */ }
}
export function clearChatDrafts(preserveAnonymousLibrary=false) {
  const keep=(key:string)=>preserveAnonymousLibrary&&(key.startsWith(PREFIX+'anonymous:role-library:')||key.startsWith(PREFIX+'anonymous:library:'))
  for(const key of memory.keys())if(!keep(key))memory.delete(key)
  try {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith(PREFIX)&&!keep(key)) sessionStorage.removeItem(key)
  } catch { /* storage can be unavailable */ }
}

/** Verified guest identity can adopt this tab's pre-session library work.
 * A pre-existing private draft wins; conflicting pre-session work has its own
 * recovery slot rather than silently replacing that draft.
 */
export function adoptAnonymousLibraryDrafts(user:string) {
  const anonymous=PREFIX+'anonymous:',prefix=PREFIX+user+':'
  const values=new Map(memory)
  try{for(const key of Object.keys(sessionStorage)){const value=sessionStorage.getItem(key);if(value)values.set(key,value)}}catch{/* memory fallback */}
  const root=anonymous+'role-library:library:new:new',destination=prefix+'role-library:library:new:new'
  const conflict=!!values.get(root)&&!!readDraft(destination)&&readDraft(destination)!==values.get(root)
  for(const [key,value] of values){
    if(!key.startsWith(anonymous)||!(key.startsWith(anonymous+'role-library:')||key.startsWith(anonymous+'library:')))continue
    if(!(key.startsWith(anonymous+'role-library:library:new:')||key.startsWith(anonymous+'library:new:'))){writeDraft(key,'');continue}
    let suffix=key.slice(anonymous.length)
    if(conflict)suffix=suffix.replace('library:new:new','library:new:recovered')
    const target=prefix+suffix,existing=readDraft(target)
    if(!existing||existing===value){writeDraft(target,value);writeDraft(key,'')}
  }
}
