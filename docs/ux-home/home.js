const shortName=value=>Array.from(value.normalize('NFC')).slice(0,20).join('');
const nameLength=value=>Array.from(value.normalize('NFC')).length;
'use strict';

// A local design prototype. All rooms and outcomes below are fictional.
const $ = (selector, root = document) => root.querySelector(selector);
const esc = (value) => String(value).replace(/[&<>"']/g, (c) => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const paths = {
  home: '<path d="M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z"/>',
  history: '<path d="M3 11a9 9 0 1 1 2.2 7M3 4v7h7M12 7v5l3 2"/>',
  door: '<path d="M5 21V4l11-2v19M3 21h18M16 5h4v16M12 12h.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 4 2c-1 .6-1.5 1-1.5 2M12 17h.01"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="1"/><path d="M15 8V3H3v13h5"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
};
const icon = (key) => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${paths[key] || paths.door}</svg>`;
const baseHistory = [
  {id:'friday', name:'Tối thứ sáu', rounds:3, ended:'09/12/2026 · 22:10', isHost:false},
  {id:'friends', name:'Nhóm bạn đại học', rounds:2, ended:'08/12/2026 · 21:35', isHost:false},
  {id:'quick', name:'Một ván trước giờ ngủ', rounds:1, ended:'06/12/2026 · 23:20', isHost:true},
];
let generation = 0;
let opener = null;
let state;

function fixture(mode) {
  const active = ['active-host','active-player','paused','offline'].includes(mode);
  const isHost = mode === 'active-host' || mode === 'paused';
  const identity = ['guest','expired','loading'].includes(mode) ? null : isHost ? 'Linh' : 'Mai';
  let groups = ['history','many-history'].includes(mode)
    ? [{id:'linh',name:'Phòng của Linh',rounds:3,ended:'10/12/2026 · 20:45',isHost:false}, ...baseHistory]
    : active ? baseHistory.slice(0,2) : [];
  if (mode === 'many-history') groups = Array.from({length:24}, (_,i) => ({
    id:`room-${i}`, name:i===0 ? 'Phòng của nhóm bạn hẹn nhau chơi sau giờ làm và cuối tuần' : `Phòng của nhóm ${i+1}`,
    rounds:i%4+1, ended:'09/12/2026 · 21:10', isHost:i%3===0,
  }));
  return {
    mode, identity, groups, view:'home', entryInline:mode==='guest'||mode==='expired',
    active:active ? {id:'linh',name:'Phòng của Linh',rounds:3,phase:'Đêm 2',paused:mode==='paused',isHost,code:'WOLFMOON1234',seatLimit:25} : null,
    join:{name:'',code:'',consent:false}, create:{name:'',room:'',seats:'12'},
    query:'', pending:false, error:'', modal:null, outcome:$('#outcome').value,
  };
}

function policy() {
  return `<details class="policy"><summary>Phạm vi công bố và lưu trữ</summary>
    <p>Sau trận, người từng tham gia phòng được xem toàn bộ chat đội, chat riêng với quản trò,
    yêu cầu role, ghi chú và quyết định của quản trò. Phòng và nhật ký trên web đủ hạn xóa sau 90 ngày
    kể từ khi kết thúc; bản sao DB được giữ tối đa 7 ngày từ lúc sao lưu. Hãy xuất nhật ký trước hạn.</p></details>`;
}

function accountButton(mobile=false) {
  const name = state.identity || (state.mode==='loading' ? 'Đang tải…' : 'Khách mới');
  return `<button type="button" data-action="account" aria-label="Tài khoản: ${esc(name)}"
    class="${mobile?'mobile-account':'account'}" ${state.mode==='loading'?'disabled':''}>
    <span class="avatar" aria-hidden="true">${state.identity?esc(name[0]):'?'}</span>
    <span class="${mobile?'account-name':'account-copy'}"><strong>${esc(name)}</strong>${mobile?'':`<small>${state.identity?'Phiên khách':'Chưa có phiên'}</small>`}</span>
    ${mobile?'':icon('more')}</button>`;
}

function nav() {
  return `<button type="button" data-nav="home" class="nav-item ${state.view==='home'?'active':''}" ${state.view==='home'?'aria-current="page"':''}>${icon('home')}Phòng của tôi</button>
    <button type="button" data-nav="history" class="nav-item ${state.view==='history'?'active':''}" ${state.view==='history'?'aria-current="page"':''}>${icon('history')}Lịch sử</button>`;
}

function actions() {
  return `<div class="actions"><button class="button primary" type="button" data-action="join">${icon('door')}Vào bằng mã</button>
    <button class="button secondary" type="button" data-action="create">${icon('plus')}Tạo phòng</button></div>`;
}

function joinForm(inline=false) {
  const id = inline ? 'entry' : 'join';
  return `<form class="form" id="${id}-form" data-intent="join" novalidate>
    ${!state.identity?`<div class="field"><label for="${id}-name">Tên hiển thị</label>
      <input id="${id}-name" name="name" value="${esc(state.join.name)}" maxlength="40" autocomplete="nickname" required aria-describedby="${id}-name-error ${id}-name-help">
      <span class="helper" id="${id}-name-help">Phiên khách được lưu trên trình duyệt này.</span><span class="error" id="${id}-name-error"></span></div>`:
      `<p class="account-inline"><span class="avatar" aria-hidden="true">${esc(state.identity[0])}</span>Vào với tên <strong>${esc(state.identity)}</strong></p>`}
    <div class="field"><label for="${id}-code">Mã phòng</label><input id="${id}-code" name="code" class="code-input" value="${esc(state.join.code)}"
      placeholder="Ví dụ: WOLFMOON1234" autocapitalize="characters" spellcheck="false" autocomplete="off" minlength="8" maxlength="16" required aria-describedby="${id}-code-error">
      <span class="error" id="${id}-code-error"></span></div>
    <div><label class="check-line" for="${id}-consent"><input id="${id}-consent" name="consent" type="checkbox" ${state.join.consent?'checked':''} aria-describedby="${id}-consent-error">
      <span>Tôi đồng ý công bố toàn bộ lịch sử sau trận, gồm chat đội và tin riêng, cho người từng tham gia phòng.</span></label>
      <span class="error" id="${id}-consent-error"></span></div>
    ${policy()}
    <div class="form-error" role="alert" id="${id}-server-error"></div>
    ${inline?'<button class="button primary" type="submit">Vào phòng</button>':''}
  </form>`;
}

function entry() {
  return `<div class="entry">
    ${state.mode==='expired'?`<div class="notice" role="status"><strong>Phiên khách đã hết hạn</strong><p>Tên hiển thị không khôi phục phiên cũ. Bạn có thể tạo phiên mới để tham gia phòng.</p></div>`:''}
    <h1>Vào phòng</h1><p>Nhập mã quản trò gửi cho bạn.</p>${joinForm(true)}
    <div class="switch-task"><span>Muốn làm quản trò?</span><button type="button" class="button secondary" data-action="create">Tạo phòng</button></div>
    <p class="key-note"><button class="text-button" type="button" data-action="account">Phiên khách và lịch sử của bạn</button></p>
  </div>`;
}

function currentRoom(stale=false) {
  const room = state.active;
  return `<section aria-labelledby="current-room-title"><p class="section-label">${stale?'Phòng đã tải lần trước':'Phòng hiện tại'}</p>
    <div class="current-room ${stale?'read-only-snapshot':''}"><div class="room-line">
      <span class="room-symbol" aria-hidden="true">${icon('door')}</span><div class="room-copy"><h2 id="current-room-title">${esc(room.name)}</h2>
      <p>Ván ${room.rounds} · ${room.isHost?'Bạn là quản trò':'Bạn là người chơi'} · Tối đa ${room.seatLimit} người</p></div>
      <span class="phase ${room.paused?'paused':''}">${room.phase}${room.paused?' · Tạm dừng':''}</span></div>
      <p class="room-note">${stale?'Thông tin này chưa được xác nhận lại. Kết nối lại để tiếp tục.':room.paused?'Quay lại phòng để xem lý do tạm dừng.':room.isHost?'Tiếp tục điều hành ván của bạn.':'Quay lại cuộc trò chuyện trong phòng.'}</p>
      <div class="actions">${stale?'':`<button class="button primary" type="button" data-action="resume" id="resume-room">Tiếp tục ${icon('arrow')}</button>`}
        <button class="text-button" type="button" data-history="${room.id}" ${stale?'disabled':''}>Lịch sử sảnh · ${room.rounds-1} ván cũ</button>
        ${stale?'':`<button class="text-button" type="button" data-action="code">Xem mã phòng</button>`}</div>
    </div></section>`;
}

function historyGroups() {
  return state.active ? [{...state.active,rounds:state.active.rounds-1,ended:'09/12/2026 · 21:10'},...state.groups] : state.groups;
}

function groupRow(room) {
  return `<div class="room-row" data-room-series="${esc(room.id)}"><span class="room-symbol" aria-hidden="true">${icon('history')}</span>
    <div class="room-copy"><h3>${esc(room.name)}</h3><p>${room.rounds} ván đã kết thúc · ${room.isHost?'Quản trò':'Người chơi'}<br><span class="small">Lần cuối: ${esc(room.ended)}</span></p></div>
    <div class="row-action"><button type="button" class="button secondary" data-history="${esc(room.id)}" aria-label="Xem lịch sử ${esc(room.name)}">Xem lịch sử</button></div></div>`;
}

function historyPage() {
  if (!state.identity) return `<h1>Lịch sử</h1><div class="empty"><h3>Chưa có phiên khách</h3><p>Lịch sử gắn với phiên đã dùng để chơi. Tạo phiên mới hoặc nhập lại cùng tên không lấy lại lịch sử của phiên cũ.</p><button type="button" class="text-button" data-nav="home">Về trang vào phòng</button></div>`;
  if (state.mode==='offline') return offlinePage();
  return `<div class="section-heading"><div class="grow"><h1>Các phòng đã chơi</h1><p>Các ván cùng sảnh nằm chung một dòng.</p></div></div>
    <div class="search"><label for="history-search">Tìm phòng<input type="search" id="history-search" placeholder="Tên phòng, có hoặc không dấu" value="${esc(state.query)}"></label><span id="history-count" class="count"></span></div>
    <div id="history-list"></div>`;
}

function offlinePage() {
  return `<h1>Phòng của tôi</h1><div class="notice" role="alert" style="margin-top:20px"><strong>Chưa tải được danh sách phòng</strong>
    <p id="load-error-copy">Kiểm tra kết nối rồi thử lại. Thông tin bên dưới có thể đã thay đổi.</p><p><button type="button" class="button secondary" data-action="retry">Thử lại</button></p></div>
    ${state.active?currentRoom(true):''}`;
}

function homePage() {
  if (state.mode==='loading') return `<h1>Đang khôi phục phiên…</h1><p class="muted small" style="margin:10px 0 24px" role="status">Đang kiểm tra phòng của bạn.</p>
    <div aria-hidden="true">${Array.from({length:3},()=>'<div class="skeleton"><span></span><div><i></i><i></i></div></div>').join('')}</div>`;
  if (state.entryInline) return entry();
  if (state.mode==='offline') return offlinePage();
  if (!state.active && !state.groups.length) return `<div class="section-heading"><div class="grow"><h1>Phòng của tôi</h1></div></div>
    <div class="empty">${icon('door')}<h2>Bạn chưa có phòng nào</h2><p style="margin-top:8px">Có mã mời? Vào phòng để chơi. Bạn cũng có thể tạo phòng và làm quản trò.</p>${actions()}</div>
    <p class="quiet-help">Lần đầu chơi?<button class="text-button" type="button" data-action="help">Xem cách vào một ván</button></p>`;
  return `<div class="section-heading"><div class="grow"><h1>Phòng của tôi</h1><p>${state.active?'Mỗi tài khoản tham gia một phòng đang hoạt động.':'Vào phòng mới hoặc xem lại những ván đã chơi.'}</p></div>${state.active?'':actions()}</div>
    ${state.active?currentRoom():''}
    <section class="history-section" aria-labelledby="recent-history"><p class="section-label" id="recent-history">${state.active?'Các phòng đã chơi khác':'Đã kết thúc'}</p>
      ${state.groups.slice(0,4).map(groupRow).join('')}
      ${state.groups.length>4?'<button type="button" class="text-button" data-nav="history">Xem toàn bộ lịch sử</button>':''}
    </section>`;
}

function render() {
  const text = state.view==='history'?'Lịch sử':'Trang chủ';
  $('#app').innerHTML = `<header class="topbar"><div class="brand"><img src="../../frontend/public/assets/v1/role-wolf-v1-128.png" alt=""><span>Ma Sói</span></div>
    <div class="top-title">${text}</div><button type="button" data-action="help" class="icon-button help-button" aria-label="Hướng dẫn">${icon('help')}</button>${accountButton(true)}</header>
    <div class="workspace"><aside class="sidebar" aria-label="Điều hướng trang chủ"><nav class="navigation" aria-label="Trang chủ">${nav()}</nav>
      ${!state.identity?'<p class="sidebar-note">Vào bằng mã phòng quản trò chia sẻ.</p>':''}
      <div class="sidebar-footer"><button type="button" data-action="help" class="nav-item sidebar-help">${icon('help')}Hướng dẫn</button>${accountButton()}</div></aside>
      <nav class="mobile-nav" aria-label="Trang chủ trên điện thoại">${nav()}</nav>
      <main id="main" class="main" tabindex="-1"><div class="content">${state.view==='history'?historyPage():homePage()}</div></main></div>`;
  if (state.view==='history' && state.identity && state.mode!=='offline') filterHistory();
}

const normalize = (value) => value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d').replace(/Đ/g,'D').toLowerCase();
function filterHistory() {
  const rooms = historyGroups().filter((room)=>normalize(room.name).includes(normalize(state.query)));
  $('#history-list').innerHTML = rooms.length ? rooms.map(groupRow).join('') : '<p class="no-results">Không có phòng phù hợp. Thử một tên khác.</p>';
  $('#history-count').textContent = `${rooms.length} phòng`;
}

function dialogFrame(title, body, footer='') {
  $('#dialog').innerHTML = `<header class="dialog-head"><h2 id="dialog-title">${esc(title)}</h2><button type="button" class="icon-button" data-action="close" aria-label="Đóng">${icon('close')}</button></header>
    <div class="dialog-body">${body}</div>${footer?`<footer class="dialog-footer">${footer}</footer>`:''}`;
}

function openModal(kind, id) {
  if (state.pending) return;
  if ((kind==='join'||kind==='create') && state.active) { announce('Bạn đã có một phòng đang hoạt động.'); $('#resume-room')?.focus(); return; }
  if (!$('#dialog').open) opener = document.activeElement;
  state.modal = kind;
  if (kind==='join') {
    dialogFrame('Vào bằng mã',joinForm(),'<button class="button secondary" type="button" data-action="close">Đóng</button><button class="button primary" type="submit" form="join-form">Vào phòng</button>');
  } else if (kind==='create') {
    dialogFrame('Tạo phòng',`<form class="form" id="create-form" data-intent="create" novalidate>
      ${!state.identity?`<div class="field"><label for="create-name">Tên hiển thị</label><input id="create-name" name="name" maxlength="40" autocomplete="nickname" value="${esc(state.create.name||state.join.name)}" required aria-describedby="create-name-error"><span class="error" id="create-name-error"></span></div>`:''}
      <div class="field"><div class="field-heading"><label for="create-room">Tên phòng</label><span id="create-room-count" class="character-count" aria-hidden="true">${nameLength(state.create.room)}/20</span></div><input id="create-room" name="room" maxlength="40" placeholder="Ví dụ: Phòng của Linh" value="${esc(state.create.room)}" required aria-describedby="create-room-limit create-room-error"><span id="create-room-limit" class="helper">Tối đa 20 ký tự.</span><span class="error" id="create-room-error"></span></div>
      <div class="field"><label for="create-seats">Số ghế người chơi</label><input id="create-seats" name="seats" type="number" min="2" max="30" value="${esc(state.create.seats)}" required aria-describedby="create-seats-help create-seats-error"><span id="create-seats-help" class="helper">Từ 2 đến 30. Quản trò không chiếm ghế.</span><span class="error" id="create-seats-error"></span></div>
      <p class="muted small">Bạn sẽ là quản trò và tự điều khiển kết quả ván.</p>${policy()}<div class="form-error" id="create-server-error" role="alert"></div></form>`,
      '<button class="button secondary" type="button" data-action="close">Đóng</button><button class="button primary" type="submit" form="create-form">Tạo phòng</button>');
  } else if (kind==='history') {
    const room = historyGroups().find((item)=>item.id===id);
    if (!room) return;
    dialogFrame(`Lịch sử · ${room.name}`,`<p class="muted small">${room.rounds} ván đã kết thúc. Chỉ người từng tham gia được xem.</p>
      ${Array.from({length:room.rounds},(_,i)=>`<div class="room-row"><div class="room-copy"><h3>Ván ${room.rounds-i}</h3><p>Đã kết thúc · ${esc(room.ended)}</p></div><div class="row-action"><button type="button" class="button secondary" data-log="${room.isHost?'host':'player'}" data-log-name="${esc(room.name)}" data-log-game="${room.rounds-i}">Xem nhật ký<span class="sr-only"> ván ${room.rounds-i}</span></button></div></div>`).join('')}`,
      '<button class="button secondary" type="button" data-action="close">Đóng</button>');
  } else if (kind==='code') {
    dialogFrame('Mã phòng',`<p class="muted">${esc(state.active.name)} · ${state.active.phase}. Quyền nhận người mới do quản trò đặt trong phòng.</p>
      <div class="field"><label for="room-code">Mã phòng</label><div class="copy-row"><input id="room-code" readonly value="${state.active.code}"><button class="button secondary" type="button" data-action="copy" aria-label="Sao chép mã phòng">${icon('copy')}</button></div></div><p class="copy-feedback" id="copy-feedback" role="status"></p>`);
  } else if (kind==='help') {
    dialogFrame('Vào một ván Ma Sói',`<ol class="help-list"><li><strong>Người chơi:</strong> lấy mã phòng từ quản trò, nhập tên hiển thị và xác nhận quy định công bố sau trận.</li>
      <li><strong>Quản trò:</strong> tạo phòng, mời người chơi, chuẩn bị bộ role rồi bắt đầu ván.</li>
      <li>Trong phòng có ba tab: <strong>Chat, Role, Quản lý</strong>. Quản trò quyết định kết quả; ứng dụng không tự xử lý kỹ năng.</li></ol>
      <p class="key-note">Phiên khách lưu trên trình duyệt này. Nhập lại tên không lấy lại ghế hoặc lịch sử của phiên cũ.</p>`);
  } else if (kind==='account') {
    dialogFrame(state.identity?`Phiên khách · ${state.identity}`:'Dùng phiên khách',`<p>Phiên khách được lưu trên trình duyệt này.</p><p class="muted">Tên hiển thị không phải thông tin đăng nhập. Nhập lại cùng tên sẽ không lấy lại ghế hay lịch sử của phiên cũ.</p>
      ${state.active?`<p class="notice">Bạn đang ${state.active.isHost?'làm quản trò':'chơi'} ở ${esc(state.active.name)}.</p>`:''}`,
      `${state.identity?'<button class="button danger" type="button" data-action="logout-warning">Đăng xuất…</button>':''}<button class="button secondary" type="button" data-action="close">Đóng</button>`);
  } else if (kind==='logout-warning') {
    dialogFrame('Đăng xuất phiên khách?',`<p>Bạn có thể mất đường quay lại ghế và nhật ký gắn với phiên này. Nhập lại tên không khôi phục được danh tính cũ.</p>
      ${state.active?`<p class="notice">Ghế vẫn thuộc phiên cũ trong ${esc(state.active.name)}. ${state.active.isHost?'Quyền quản trò của bạn cũng gắn với phiên đó.':''}</p>`:''}`,
      '<button type="button" class="button danger" data-action="logout-confirm">Đăng xuất phiên khách</button><button type="button" class="button primary" data-action="close" autofocus>Giữ phiên</button>');
  }
  if (!$('#dialog').open) $('#dialog').showModal();
  if (kind==='join') $('#dialog [name="code"]').focus();
  if (kind==='join' && !state.identity) $('#dialog [name="name"]').focus();
  if (kind==='create') $('#dialog input').focus();
  if (kind==='logout-warning') $('#dialog .primary[data-action="close"]').focus();
}

function announce(text) { $('#announcement').textContent = text; }
function closeDialog() { if (!state.pending) $('#dialog').close(); }
$('#dialog').addEventListener('close',()=>{ state.modal=null; if (opener?.isConnected) opener.focus(); });
$('#dialog').addEventListener('cancel',(event)=>{ if (state.pending) event.preventDefault(); });
$('#dialog').addEventListener('keydown',(event)=>{
  if (event.key!=='Tab') return;
  const dialog=$('#dialog');
  const items=Array.from(dialog.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),summary,a[href],[tabindex="0"]'))
    .filter((element)=>element.getClientRects().length>0);
  if (!items.length) { event.preventDefault();return; }
  const first=items[0],last=items[items.length-1],active=document.activeElement;
  if (event.shiftKey && (active===first || active===dialog)) { event.preventDefault();last.focus(); }
  else if (!event.shiftKey && (active===last || active===dialog)) { event.preventDefault();first.focus(); }
});

function routeToRoom(actor, stage='lobby', tab='chat/general', room={}) {
  const target = new URL('../ux-1/wireframes.html', location.href);
  target.searchParams.set('actor',actor); target.searchParams.set('stage',stage); target.hash=tab;
  target.searchParams.set('room',room.name || state.active?.name || 'Phòng của Linh');
  target.searchParams.set('code',room.code || state.active?.code || state.join.code || 'WOLFMOON1234');
  if (room.game) target.searchParams.set('game',String(room.game));
  location.assign(target.href);
}

const errorCopy = {
  missing:'Không tìm thấy phòng với mã này. Kiểm tra lại mã quản trò gửi.',
  closed:'Phòng đã đóng đăng ký. Nhờ quản trò mở lại trước khi vào.',
  full:'Phòng đã hết ghế. Bạn có thể thử lại sau khi quản trò điều chỉnh.',
  conflict:'Bạn đã có một phòng đang hoạt động. Danh sách phòng đã được cập nhật.',
  rate:'Bạn đã thử quá nhiều lần. Chờ một chút rồi gửi lại.',
  network:'Chưa kết nối được. Thông tin bạn nhập vẫn được giữ; hãy thử lại.',
};

function validate(form, intent) {
  let first = null;
  const check = (name, valid, text) => {
    const input = form.elements.namedItem(name);
    if (!input) return;
    const error = $(`#${input.id}-error`);
    if (error) error.textContent=valid?'':text;
    input.setAttribute('aria-invalid',valid?'false':'true');
    if (!valid && !first) first=input;
  };
  if (!state.identity) check('name',Boolean(form.elements.name.value.trim()),'Nhập tên hiển thị của bạn.');
  if (intent==='join') {
    const code=form.elements.code.value.trim().toUpperCase();
    check('code',code.length>=8 && code.length<=16,'Mã phòng dài 8–16 ký tự. Kiểm tra mã quản trò gửi.');
    check('consent',form.elements.consent.checked,'Cần đồng ý quy định trước khi tham gia.');
  } else {
    check('room',Boolean(form.elements.room.value.trim()),'Nhập tên phòng.');
    const seats=Number(form.elements.seats.value);
    check('seats',Number.isInteger(seats)&&seats>=2&&seats<=30,'Chọn từ 2 đến 30 ghế.');
  }
  first?.focus(); return !first;
}

document.addEventListener('input',(event)=>{
  const input=event.target;
  if (input.id==='history-search') { state.query=input.value; filterHistory(); return; }
  const form=input.closest('form[data-intent]');
  if (!form) return;
  const intent=form.dataset.intent;
  if(input.name==='name'||input.name==='room')input.value=shortName(input.value);
  state[intent][input.name]=input.type==='checkbox'?input.checked:input.value;
  if (intent==='create' && input.name==='room') $('#create-room-count').textContent=`${nameLength(input.value)}/20`;
  if (input.name==='code') { state.join.code=input.value.toUpperCase(); input.value=state.join.code; }
  const error=$(`#${input.id}-error`); if (error) error.textContent=''; input.removeAttribute('aria-invalid');
});
document.addEventListener('change',(event)=>{
  const input=event.target;
  if (input.matches('input[type="checkbox"]')) state.join.consent=input.checked;
});

document.addEventListener('submit',(event)=>{
  const form=event.target;
  if (!form.matches('[data-intent]')) return;
  event.preventDefault(); if (state.pending) return;
  const intent=form.dataset.intent;
  if (!validate(form,intent)) return;
  if (state.active) { closeDialog(); render(); return; }
  const name=state.identity||form.elements.name.value.trim();
  const createdName=intent==='create'?form.elements.room.value.trim():null;
  state.pending=true;
  const stamp=generation;
  const submit=document.querySelector(`[form="${form.id}"]`) || $('button[type="submit"]',form);
  const previous=submit.textContent; submit.disabled=true; submit.textContent=intent==='join'?'Đang vào phòng…':'Đang tạo phòng…';
  const error=$(`#${intent==='join'?(form.id==='entry-form'?'entry':'join'):'create'}-server-error`); error.textContent='';
  if ($('#dialog').open) $('#dialog [data-action="close"]').disabled=true;
  setTimeout(()=>{
    if (stamp!==generation) return;
    state.pending=false;
    if (state.outcome==='success') { routeToRoom(intent==='create'?'host':'player','lobby','chat/general',intent==='create'?{name:createdName,code:'MOCKROOM1234'}:{}); return; }
    if (state.outcome==='conflict') {
      if ($('#dialog').open) $('#dialog').close();
      state=fixture('active-player');state.identity=name;state.entryInline=false;render();announce(errorCopy.conflict);$('#resume-room').focus();return;
    }
    if (state.outcome!=='network' && !state.identity) {
      // Guest creation may succeed before the room rejects a code. Keep that session.
      state.identity=name; $('.account', $('#app'))?.replaceWith(nodeFrom(accountButton()));
      $('.mobile-account', $('#app'))?.replaceWith(nodeFrom(accountButton(true)));
      if (form.elements.name) form.elements.name.readOnly=true;
      const helper=$('.field .helper',form);
      if (helper) helper.textContent=`Phiên ${name} đã được tạo. Bạn có thể thử lại mã phòng.`;
    }
    submit.disabled=false;submit.textContent=previous;
    if ($('#dialog').open) $('#dialog [data-action="close"]').disabled=false;
    error.textContent=errorCopy[state.outcome];
    error.setAttribute('tabindex','-1');error.focus();
    announce(errorCopy[state.outcome]);
  },400);
});

function nodeFrom(html) { const template=document.createElement('template');template.innerHTML=html;return template.content.firstElementChild; }

document.addEventListener('click',async(event)=>{
  const button=event.target.closest('button'); if (!button || button.disabled) return;
  if (button.dataset.nav) {
    if (state.pending) return;
    if (state.mode==='loading') { announce('Đang khôi phục phiên của bạn.');return; }
    state.view=button.dataset.nav; render(); $('#main').focus(); return;
  }
  if (button.dataset.history) { openModal('history',button.dataset.history); return; }
  if (button.dataset.log) { routeToRoom(button.dataset.log,'finished','management/history',{name:button.dataset.logName,game:button.dataset.logGame});return; }
  const action=button.dataset.action;
  if (['join','create','account','help','code','logout-warning'].includes(action)) { openModal(action);return; }
  if (action==='close') { closeDialog();return; }
  if (action==='resume') { routeToRoom(state.active.isHost?'host':'player','playing','chat/general',{name:state.active.name,code:state.active.code,game:state.active.rounds});return; }
  if (action==='retry') {
    if (state.outcome==='network') {
      const copy='Vẫn chưa kết nối được. Kiểm tra mạng rồi thử lại.';
      $('#load-error-copy').textContent=copy;announce(copy);return;
    }
    state.mode='active-player';state.view='home';render();announce('Đã tải lại phòng của bạn.');return;
  }
  if (action==='copy') {
    const field=$('#room-code');field.focus();field.select();
    try { await navigator.clipboard.writeText(field.value);$('#copy-feedback').textContent='Đã sao chép mã phòng.'; }
    catch { $('#copy-feedback').textContent='Mã đã được chọn. Hãy sao chép bằng bàn phím hoặc menu của thiết bị.'; }
    return;
  }
  if (action==='logout-confirm') {
    closeDialog();state=fixture('guest');state.outcome=$('#outcome').value;render();announce('Đã đăng xuất phiên khách.');
  }
});

function reset(mode) {
  generation++; if ($('#dialog').open) $('#dialog').close();
  state=fixture(mode);render();
  const url=new URL(location.href);url.searchParams.set('scene',mode);
  try { history.replaceState(null,'',url); } catch { /* file:// restriction in some browsers */ }
}
$('#scenario').addEventListener('change',()=>reset($('#scenario').value));
$('#outcome').addEventListener('change',()=>{state.outcome=$('#outcome').value;});
$('#reset').addEventListener('click',()=>reset($('#scenario').value));
const requested=new URL(location.href).searchParams.get('scene');
if (requested && Array.from($('#scenario').options).some((item)=>item.value===requested)) $('#scenario').value=requested;
new ResizeObserver(()=>document.documentElement.style.setProperty('--review-height',`${$('#reviewbar').getBoundingClientRect().height}px`)).observe($('#reviewbar'));
reset($('#scenario').value);
