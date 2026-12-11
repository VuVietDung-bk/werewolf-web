import type { TranscriptEvent, TranscriptInfo } from './api'

const labels: Record<string, string> = {
  'role_set.applied':'Nạp bộ từ thư viện', 'role_set.preferences_updated':'Lưu cách phát role', 'role_set.renamed':'Đổi tên bộ role', 'role_set.sample_added':'Nạp bộ role mẫu',
  'role.created':'Tạo role', 'role.updated':'Chỉnh sửa role', 'role.deleted':'Xóa role', 'role.quantity_updated':'Đổi số bản role',
  'content.notice_edited':'Sửa thông báo', 'content.notice_deleted':'Xóa thông báo',
  'room.created': 'Tạo phòng', 'room.settings_updated': 'Đổi cài đặt phòng',
  'room.cancelled': 'Đóng sảnh', 'member.joined': 'Vào phòng',
  'member.left': 'Rời phòng', 'member.kicked': 'Quản trò loại người chơi',
  'member.reconsented': 'Xác nhận quy định công bố',
  'chat.policy_changed': 'Đổi quyền chat', 'chat.mute_changed': 'Đổi quyền gửi chat cá nhân',

  'roles.draft_started': 'Bắt đầu chọn role', 'roles.draft_offered': 'Đưa ra các role',
  'roles.draft_chosen': 'Chốt role', 'roles.draft_completed': 'Hoàn tất chọn role',
  'roles.distributed': 'Phát role ngẫu nhiên', 'role.request_submitted': 'Gửi yêu cầu role',
  'role.request_reviewed': 'Phản hồi yêu cầu role', 'role.request_withdrawn': 'Rút yêu cầu role',
  'chat.sent': 'Tin nhắn', 'chat.revised': 'Sửa hoặc xóa tin nhắn',
  'chat.reaction_decided': 'Thao tác reaction', 'chat.reaction_changed': 'Thêm hoặc gỡ reaction',
  'vote.ballot_published': 'Phiếu công khai',
  'vote.opened': 'Mở vote', 'vote.ballot_submitted': 'Bỏ hoặc đổi phiếu',
  'vote.closed': 'Đóng vote', 'vote.decided': 'Quản trò chốt vote',
  'vote.publication_decided': 'Chọn cách công bố vote', 'vote.result_announced': 'Công bố vote',
  'player.kill': 'Đánh dấu chết', 'player.revive': 'Hồi sinh',
  'player.note': 'Ghi chú quản trò', 'player.add_effect': 'Thêm hiệu ứng',
  'player.remove_effect': 'Gỡ hiệu ứng', 'player.change_role': 'Đổi role',
  'player.change_faction': 'Đổi phe', 'player.change_team': 'Đổi đội chat',
  'player.publication_disposition_decided': 'Giữ hoặc bỏ thông báo',
  'player.announcement_decided': 'Chốt thông báo trạng thái',
  'player.announcement_scheduled': 'Hẹn công bố trạng thái',
  'player.death_announced': 'Công bố người chết',
  'player.revival_announced': 'Công bố hồi sinh',
  'player.private_message_sent': 'Tin riêng quản trò',
  'player.public_status_changed': 'Cập nhật trạng thái công khai',
  'event.announcement_message_decided': 'Gửi hoặc hẹn tin thông báo',
  'event.scheduled_announcement_edited': 'Sửa lịch thông báo',
  'event.custom_announcement': 'Thông báo công khai',
  'event.announcement_scheduled': 'Hẹn thông báo công khai',
  'event.scheduled_announcement_released': 'Đăng thông báo đã hẹn',
  'event.scheduled_announcement_cancelled': 'Hủy thông báo đã hẹn',
  'event.correction_decided': 'Đính chính quyết định',
  'event.public_correction': 'Công bố đính chính',
  'content.revision_decided': 'Sửa hoặc xóa nội dung',
  'content.note_revision_decided': 'Sửa hoặc xóa ghi chú',
  'game.started': 'Bắt đầu trận', 'game.phase_advanced': 'Chuyển pha',
  'game.finished': 'Kết thúc trận', 'game.paused': 'Tạm dừng trận',
  'game.resumed': 'Tiếp tục trận',
  'room.next_game_opened': 'Mở ván mới',
}

function object(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function named(value: unknown, map: Record<string, string>): string {
  if (typeof value !== 'string') return ''
  return map[value] ?? value
}


export function eventTitle(item: TranscriptEvent): string {
  const action=object(item.payload.request).action??item.payload.action
  if(['chat.revised','content.revision_decided','content.note_revision_decided'].includes(item.kind)){
    const noun=item.kind==='content.note_revision_decided'?'ghi chú':item.kind==='chat.revised'?'tin nhắn':'nội dung'
    return `${action==='delete'?'Xóa':action==='edit'?'Sửa':'Cập nhật'} ${noun}`
  }
  return labels[item.kind]??'Sự kiện trong ván'
}

const brief=(value:unknown)=>String(value??'Không có').slice(0,160)
const roleFields: Record<string,string>={name:'Tên',description:'Mô tả',faction_label:'Phe',seer_result:'Tiên tri soi ra',team_chat_label:'Đội chat',quantity:'Số bản',role_kind:'Loại',request_phases:'Pha gửi yêu cầu',request_when_dead:'Gửi yêu cầu khi chết',host_contact:'Quyền chat quản trò'}
function roleValue(key:string,value:unknown):string{
  if(key==='role_kind')return value==='active'?'Chủ động':'Bị động'
  if(key==='host_contact'){const data=object(value);return `Tự mở: ${data.can_initiate?'có':'không'}; pha: ${roleValue('request_phases',data.initiate_phases)}; trả lời: ${data.reply_allowed?'có':'không'}; khi chết: ${data.when_dead?'có':'không'}`}
  if(Array.isArray(value))return value.map(item=>item==='day'?'ngày':item==='night'?'đêm':String(item)).join(', ')||'Không có'
  return typeof value==='boolean'?(value?'Có':'Không'):brief(value)
}
export function groupEvents(events:TranscriptEvent[]):TranscriptEvent[][]{
  const groups:TranscriptEvent[][]=[]
  for(const event of events){
    const previous=groups.at(-1)
    const related=previous?.some(item=>item.related_event_ids.includes(event.id)||event.related_event_ids.includes(item.id)
      ||item.client_request_id&&item.client_request_id===event.client_request_id)
    if(related)previous!.push(event);else groups.push([event])
  }
  return groups
}

export function summary(item: TranscriptEvent, info: TranscriptInfo): string {
  const payload = item.payload
  const request = object(payload.request)
  if(item.kind==='role.quantity_updated')return `${payload.name??named(payload.role_id,info.roles)}: ${payload.previous??'?'} → ${payload.quantity??'?'} bản`
  if(item.kind==='role_set.applied')return `${payload.mode==='add'?'Thêm':'Thay bộ'} ${payload.name??''} · ${Array.isArray(payload.roles)?payload.roles.length:0} role · bản danh mục ${payload.catalog_version??'?'} · nguồn ${payload.source_version??'đã sao chép'}`
  if(item.kind==='role_set.preferences_updated'){const prefs=object(payload.distribution_preferences);return `Cách phát: ${prefs.mode==='draft'?'chọn 1–3':'ngẫu nhiên'} · ${Array.isArray(prefs.candidate_role_ids)?prefs.candidate_role_ids.length:0} ứng viên`}
  if(item.kind==='role_set.sample_added')return 'Đã thêm bộ role mẫu vào thư viện.'
  if(item.kind==='role_set.renamed')return `Tên bộ role: ${payload.name??''}`
  if(item.kind==='role.created'||item.kind==='role.deleted')return `${payload.name??''} · ${payload.faction_label??''}`
  if(item.kind==='role.updated'){
    const before=object(payload.previous),after=Object.keys(object(payload.current)).length?object(payload.current):payload
    const changes=Object.entries(roleFields).filter(([key])=>JSON.stringify(before[key])!==JSON.stringify(after[key])).map(([key,label])=>`${label}: ${Object.keys(before).length?roleValue(key,before[key])+' → ':''}${roleValue(key,after[key])}`)
    return `${payload.name??after.name??'Role'} · ${changes.join(' · ')||'Không đổi luật role'}`
  }
  if(['chat.revised','content.revision_decided','content.note_revision_decided'].includes(item.kind)){
    const action=request.action??payload.action,before=payload.previous_text??item.before,after=payload.new_text??item.after??payload.text
    return action==='delete'?`Đã xóa: ${brief(before??'xem bản gốc trong sự kiện liên quan')}`:`${brief(before??'xem bản gốc')} → ${brief(after)}`
  }
  if(['player.change_role','player.change_faction','player.change_team'].includes(item.kind)){
    const before=object(item.before),after=object(item.after)
    const key=item.kind==='player.change_role'?'role_id':item.kind==='player.change_faction'?'faction_label':'team_chat_label'
    const value=(data:Record<string,unknown>)=>key==='role_id'?named(data[key],info.roles):brief(data[key])
    return `${item.subject_name??''}: ${Object.keys(before).length?value(before)+' → ':''}${value(after)}`
  }

  if (item.kind === 'roles.draft_started') {
    const order = Array.isArray(payload.turn_order) ? payload.turn_order.map((id) => named(id, info.members)) : []
    const first = Array.isArray(payload.first_offers) ? payload.first_offers.map((id) => named(id, info.roles)) : []
    return `Thứ tự chọn: ${order.join(' → ') || 'xem dữ liệu gốc'}${first.length ? ` · Lượt đầu: ${first.join(' / ')}` : ''}`
  }
  if (item.kind === 'roles.draft_offered') {
    const offers = Array.isArray(payload.offers) ? payload.offers.map((id) => named(id, info.roles)) : []
    return `${named(payload.user_id, info.members)} · ${offers.join(' / ')}`
  }
  if (item.kind === 'roles.draft_chosen') {
    const mode: Record<string, string> = { self: 'tự chọn', self_random: 'tự lấy ngẫu nhiên', host_random: 'quản trò chọn ngẫu nhiên' }
    const offered = Array.isArray(payload.offers) ? payload.offers.map((id) => named(id, info.roles)).join(' / ') : ''
    return `${named(payload.user_id, info.members)} → ${named(payload.chosen_role_id, info.roles)} · ${mode[String(payload.choice_mode)] ?? String(payload.choice_mode)}${offered ? ` · Đã mời: ${offered}` : ''}`
  }
  if (item.kind === 'roles.distributed') {
    const assignments = Array.isArray(payload.assignments) ? payload.assignments.map((value) => {
      const assignment = object(value)
      return `${named(assignment.user_id, info.members)}: ${named(assignment.role_id, info.roles)}`
    }) : []
    return `Phát ngẫu nhiên · ${assignments.join(' · ')}`
  }
  if (item.kind === 'chat.sent') {
    const channel: Record<string, string> = { common: 'Chat chung', team: 'Chat đội', host: 'Chat quản trò' }
    const recipient = payload.channel === 'host' ? ` với ${named(payload.participant_user_id, info.members)}` : ''
    return `${channel[String(payload.channel)] ?? String(payload.channel)}${recipient}: ${String(request.text ?? '')}`
  }
  if(item.kind==='chat.reaction_decided'||item.kind==='chat.reaction_changed'){
    const data=item.kind==='chat.reaction_decided'?request:payload
    return `${data.present?'Thêm':'Gỡ'} ${String(data.emoji??'')}${payload.changed===false?' · không đổi trạng thái':''}`
  }
  if (item.kind === 'vote.opened') return `Ngày ${payload.day_number ?? 0} · ${payload.visibility === 'public' ? 'Công khai' : 'Bí mật'}`
  if (item.kind === 'vote.ballot_submitted') {
    const choice = request.choice === 'target' ? named(request.target_user_id, info.members)
      : request.choice === 'skip' ? 'bỏ qua' : 'rút phiếu'
    return `Phiếu của ${item.actor_name ?? 'người chơi'}: ${choice}`
  }
  if (item.kind === 'vote.decided') {
    const tally = Array.isArray(payload.tally) ? payload.tally.map((value) => {
      const counted = object(value)
      return `${named(counted.target_user_id, info.members)} ${counted.count ?? 0}`
    }) : []
    return `${String(request.decision_text ?? '')} · Phiếu: ${tally.join(', ') || 'không có'} · Bỏ qua ${payload.skip_count ?? 0} · Chưa gửi ${payload.not_submitted_count ?? 0}`
  }
  if (item.kind === 'player.publication_disposition_decided') {
    return `${item.subject_name ?? 'Người chơi'}: ${payload.new_disposition === 'held' ? 'giữ thông báo' : 'bỏ thông báo'}`
  }
  if (item.kind === 'game.phase_advanced' || item.kind === 'game.started') {
    return `${item.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${item.round_number ?? 0}`
  }
  const text = request.text ?? payload.text ?? payload.new_text ?? request.decision_text
    ?? request.reply_text ?? payload.reply_text ?? request.corrected_text
  if (typeof text === 'string' && text) return text
  if (item.subject_name) return item.subject_name
  if (item.kind === 'game.finished') return `${payload.result_label ?? info.result_label ?? ''}`
  return ''
}
