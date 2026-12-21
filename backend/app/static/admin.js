// 山羊青旅訂房後台（網頁版）。所有畫面都用 DOM API 建立，不把資料當 HTML 插入。
'use strict';

const STATUS = { pending: '待付款', reported: '已回報待對帳', confirmed: '已確認', closed: '已關閉付款', expired: '逾期', cancelled: '已取消' };
const METHOD = { bank_transfer: '銀行轉帳', linepay_qr: 'LINE Pay 收款碼' };
const EVENT = { created: '建立', agreed: '客人同意須知', reported: '客人回報付款', confirmed: '確認訂金', closed: '關閉付款', reopened: '重新開啟', expired: '逾期', cancelled: '取消', updated: '修改', report_rejected: '退回回報', email_sent: '確認信已寄出', email_failed: '確認信寄送失敗', email_requeued: '重寄確認信' };
const TABS = [['bookings', '訂單'], ['new', '新增訂房'], ['rooms', '房型'], ['settings', '設定']];

const view = document.getElementById('view');
const tabs = document.getElementById('tabs');
const who = document.getElementById('who');
let listFilter = { status: '', q: '' };

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (v === true) el.setAttribute(k, '');
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null && c !== false) el.append(c.nodeType ? c : String(c));
  return el;
}

async function api(method, path, body) {
  const res = await fetch('/api/admin' + path, {
    method,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'goat-admin' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== '/login') { showLogin(); throw new Error(data.detail || '請重新登入'); }
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '操作失敗');
  return data;
}

function toast(message, isError) {
  const el = document.getElementById('toast');
  el.textContent = message;
  el.className = 'toast' + (isError ? ' error' : '');
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { el.hidden = true; }, 3500);
}
const guard = (fn) => async (...args) => { try { await fn(...args); } catch (e) { toast(e.message, true); } };

const money = (n) => 'NT$ ' + Number(n).toLocaleString('en-US');
const localTime = (iso) => iso ? new Date(iso).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—';
// <input type="datetime-local"> 的值一律當作台北時間
const toInput = (iso) => iso ? new Date(new Date(iso).getTime() + 8 * 3600e3).toISOString().slice(0, 16) : '';
const fromInput = (value) => value ? value + ':00+08:00' : null;

const render = (...nodes) => view.replaceChildren(...nodes.filter(Boolean));
function field(label, input) { return h('label', {}, label, input); }
function formValues(form) { return Object.fromEntries(new FormData(form).entries()); }

// ── 登入 ──────────────────────────────────────────
function showLogin() {
  tabs.hidden = true;
  who.replaceChildren();
  const form = h('form', { class: 'card login', onsubmit: guard(async (e) => {
    e.preventDefault();
    const v = formValues(form);
    const data = await api('POST', '/login', { username: v.username, password: v.password });
    start(data.staff);
  }) },
    h('h2', {}, '登入'),
    field('帳號', h('input', { name: 'username', autocomplete: 'username', autocapitalize: 'none', required: true })),
    field('密碼', h('input', { name: 'password', type: 'password', autocomplete: 'current-password', required: true })),
    h('button', { class: 'primary', type: 'submit' }, '登入'));
  view.replaceChildren(form);
}

function start(staff) {
  who.replaceChildren(staff.display_name, h('button', { onclick: guard(async () => { await api('POST', '/logout'); showLogin(); }) }, '登出'));
  tabs.hidden = false;
  go('bookings');
}

function go(tab, arg) {
  tabs.replaceChildren(...TABS.map(([key, label]) => h('button', { 'aria-current': String(key === tab), onclick: () => go(key) }, label)));
  ({ bookings: showBookings, new: showNew, rooms: showRooms, settings: showSettings, detail: showDetail })[tab](arg).catch((e) => toast(e.message, true));
}

// ── 訂單列表 ──────────────────────────────────────
async function showBookings() {
  const params = new URLSearchParams();
  if (listFilter.status) params.set('status', listFilter.status);
  if (listFilter.q) params.set('q', listFilter.q);
  const list = await api('GET', '/bookings?' + params);
  const chips = h('div', { class: 'chips' }, [['', '全部'], ...Object.entries(STATUS)].map(([key, label]) =>
    h('button', { 'aria-pressed': String(listFilter.status === key), onclick: () => { listFilter.status = key; go('bookings'); } }, label)));
  const search = h('input', { type: 'search', placeholder: '搜尋姓名、電話、Email、訂單編號', value: listFilter.q });
  search.addEventListener('change', () => { listFilter.q = search.value; go('bookings'); });
  view.replaceChildren(chips, h('div', { class: 'card' }, search),
    ...(list.length ? list.map((b) => h('div', { class: 'card item', onclick: () => go('detail', b.id) },
      h('div', { class: 'head' }, h('span', {}, b.guest_name), h('span', { class: 'badge ' + b.status }, STATUS[b.status])),
      h('div', {}, `${b.check_in} → ${b.check_out}（${b.nights} 晚）　${b.room_type_name}`),
      h('div', { class: 'muted' }, `${b.code}　訂金 ${money(b.deposit_amount)}` + (b.status === 'pending' ? `　期限 ${localTime(b.expires_at)}` : ''))))
      : [h('p', { class: 'muted' }, '沒有符合的訂單。')]));
}

// ── 新增訂房 ──────────────────────────────────────
async function showNew() {
  const [rooms, settings] = await Promise.all([api('GET', '/room-types'), api('GET', '/settings')]);
  const active = rooms.filter((r) => r.is_active);
  if (!active.length) { view.replaceChildren(h('p', { class: 'warn' }, '請先到「房型」新增至少一個房型。')); return; }
  const defaultExpiry = toInput(new Date(Date.now() + Number(settings.link_valid_hours) * 3600e3).toISOString());
  const form = h('form', { class: 'card', onsubmit: guard(async (e) => {
    e.preventDefault();
    const v = formValues(form);
    const payload = {
      guest_name: v.guest_name, guest_phone: v.guest_phone, guest_email: v.guest_email,
      check_in: v.check_in, check_out: v.check_out, room_type_id: Number(v.room_type_id),
      room_count: Number(v.room_count), guest_count: Number(v.guest_count),
      total_amount: Number(v.total_amount), deposit_amount: Number(v.deposit_amount),
      guest_note: v.guest_note, internal_note: v.internal_note, expires_at: fromInput(v.expires_at),
    };
    if (v.free_cancel_until) payload.free_cancel_until = fromInput(v.free_cancel_until);
    const b = await api('POST', '/bookings', payload);
    toast('已建立訂房 ' + b.code);
    go('detail', b.id);
  }) },
    h('h2', {}, '新增訂房'),
    h('div', { class: 'grid' },
      field('客人姓名', h('input', { name: 'guest_name', required: true, maxlength: 60 })),
      field('電話', h('input', { name: 'guest_phone', type: 'tel', maxlength: 30 })),
      field('Email（確認信寄到這裡）', h('input', { name: 'guest_email', type: 'email', required: true })),
      field('入住日期', h('input', { name: 'check_in', type: 'date', required: true })),
      field('退房日期', h('input', { name: 'check_out', type: 'date', required: true })),
      field('房型', h('select', { name: 'room_type_id' }, active.map((r) => h('option', { value: r.id }, `${r.name}（${r.capacity} 人）`)))),
      field('間數', h('input', { name: 'room_count', type: 'number', min: 1, value: 1, required: true })),
      field('入住人數', h('input', { name: 'guest_count', type: 'number', min: 1, value: 2, required: true })),
      field('總金額', h('input', { name: 'total_amount', type: 'number', min: 0, required: true, inputmode: 'numeric' })),
      field('訂金', h('input', { name: 'deposit_amount', type: 'number', min: 0, required: true, inputmode: 'numeric' })),
      field('連結有效期限', h('input', { name: 'expires_at', type: 'datetime-local', value: defaultExpiry, required: true })),
      field(`免費取消期限（留空＝入住前 ${settings.free_cancel_days} 天）`, h('input', { name: 'free_cancel_until', type: 'datetime-local' }))),
    h('h3', {}, '備註'),
    h('div', { class: 'grid' },
      field('給客人的備註（會顯示在頁面與確認信）', h('textarea', { name: 'guest_note' })),
      field('內部備註（客人看不到）', h('textarea', { name: 'internal_note' }))),
    h('p', {}, h('button', { class: 'primary', type: 'submit' }, '建立並產生專屬連結')));
  view.replaceChildren(form);
}

// ── 訂單明細 ──────────────────────────────────────
async function showDetail(id) {
  const b = await api('GET', '/bookings/' + id);
  const act = (action, label, cls, ask) => h('button', { class: cls || '', onclick: guard(async () => {
    const payload = {};
    if (ask) { const reason = prompt(ask); if (reason === null) return; payload.reason = reason; }
    await api('POST', `/bookings/${id}/${action}`, payload);
    toast(label + '：完成');
    go('detail', id);
  }) }, label);
  const actions = [];
  if (b.status === 'reported') actions.push(act('confirm', '已收到訂金，確認訂房', 'primary'), act('reject-report', '查無款項，退回', '', '退回原因（會記在紀錄裡）：'));
  if (b.status === 'pending') actions.push(act('confirm', '直接確認（已另外收款）', ''), act('close', '關閉付款', 'danger', '關閉原因（例如：訂房平台已售出）：'));
  if (b.status === 'closed' || b.status === 'expired') actions.push(act('reopen', '重新開啟付款', 'primary'));
  if (b.status === 'confirmed') actions.push(act('resend-email', '重寄確認信', ''));
  if (b.status !== 'cancelled') actions.push(act('cancel', '取消訂單', 'danger', '取消原因：'));

  const kv = (pairs) => h('dl', { class: 'kv' }, pairs.filter(Boolean).flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]));
  const report = b.payment_method === 'bank_transfer' ? (b.bank_last5 ? `帳號後五碼 ${b.bank_last5}` : '尚未回報')
    : b.payment_method === 'linepay_qr' ? (b.linepay_payer_name ? `付款人 ${b.linepay_payer_name}，時間 ${b.linepay_paid_at}` : '尚未回報') : '—';

  render(
    h('p', {}, h('button', { onclick: () => go('bookings') }, '← 返回列表')),
    h('div', { class: 'card' },
      h('div', { class: 'item' }, h('div', { class: 'head' }, h('span', {}, `${b.guest_name}　${b.code}`), h('span', { class: 'badge ' + b.status }, STATUS[b.status]))),
      b.status === 'closed' ? h('p', { class: 'muted' }, b.close_reason === 'taken' ? '原因：同房型同日期已有其他訂單先完成付款回報' : '原因：管理員關閉') : null,
      h('div', { class: 'row', style: 'margin-top:12px' }, actions)),
    b.overlapping.length ? h('div', { class: 'warn' }, '同房型、日期重疊的其他訂單：',
      h('ul', {}, b.overlapping.map((o) => h('li', {}, h('a', { href: '#', onclick: (e) => { e.preventDefault(); go('detail', o.id); } }, `${o.code} ${o.guest_name}`), `　${o.check_in} → ${o.check_out}　${o.status_label}`)))) : null,
    h('div', { class: 'card' }, h('h3', { style: 'margin-top:0' }, '專屬連結'),
      h('div', { class: 'link' }, b.link),
      h('div', { class: 'row', style: 'margin-top:8px' },
        h('button', { onclick: guard(async () => { await navigator.clipboard.writeText(b.link); toast('已複製連結'); }) }, '複製連結'),
        h('a', { href: b.link, target: '_blank', rel: 'noopener' }, '開啟客人頁面'),
        h('span', { class: 'muted' }, b.status === 'pending' ? `有效至 ${localTime(b.expires_at)}` : ''))),
    h('div', { class: 'card' }, kv([
      ['入住／退房', `${b.check_in} → ${b.check_out}（${b.nights} 晚）`],
      ['房型', `${b.room_type_name} × ${b.room_count}，${b.guest_count} 人`],
      ['總金額', money(b.total_amount)], ['訂金', money(b.deposit_amount)], ['餘款', money(b.balance_amount)],
      ['電話', b.guest_phone || '—'], ['Email', b.guest_email],
      ['免費取消期限', b.free_cancel_until ? localTime(b.free_cancel_until) : '無'],
      ['同意須知', b.agreed_at ? localTime(b.agreed_at) : '尚未同意'],
      ['訂金方式', METHOD[b.payment_method] || '尚未選擇'], ['付款回報', report],
      b.reported_at && ['回報時間', localTime(b.reported_at)],
      b.confirmed_at && ['確認時間', localTime(b.confirmed_at)],
      b.guest_note && ['給客人的備註', b.guest_note],
      b.internal_note && ['內部備註', b.internal_note],
    ])),
    b.emails.length ? h('div', { class: 'card' }, h('h3', { style: 'margin-top:0' }, '信件'),
      h('ul', { class: 'events' }, b.emails.map((m) => h('li', {}, `${m.subject} → ${m.to_email}：${{ pending: '待寄', sending: '寄送中', sent: '已寄出 ' + localTime(m.sent_at), failed: '失敗（' + m.last_error + '）' }[m.status]}`)))) : null,
    h('div', { class: 'card' }, h('h3', { style: 'margin-top:0' }, '紀錄'),
      h('ul', { class: 'events' }, b.events.map((e) => h('li', {}, `${localTime(e.created_at)}　${EVENT[e.event] || e.event}` + (e.staff_name ? `（${e.staff_name}）` : '') + (e.detail ? `：${e.detail}` : ''))))));
}

// ── 房型 ──────────────────────────────────────────
async function showRooms() {
  const rooms = await api('GET', '/room-types');
  const roomForm = (room) => {
    const form = h('form', { class: 'card', onsubmit: guard(async (e) => {
      e.preventDefault();
      const v = formValues(form);
      const payload = { name: v.name, capacity: Number(v.capacity), base_price: Number(v.base_price), quantity: Number(v.quantity), is_active: form.elements.is_active.checked };
      await (room ? api('PATCH', '/room-types/' + room.id, payload) : api('POST', '/room-types', payload));
      toast('已儲存');
      go('rooms');
    }) },
      h('div', { class: 'grid' },
        field('房型名稱', h('input', { name: 'name', required: true, maxlength: 40, value: room ? room.name : '' })),
        field('可住人數', h('input', { name: 'capacity', type: 'number', min: 1, required: true, value: room ? room.capacity : 2 })),
        field('參考價／晚', h('input', { name: 'base_price', type: 'number', min: 0, required: true, value: room ? room.base_price : 0 })),
        field('間數（先付先贏用）', h('input', { name: 'quantity', type: 'number', min: 1, required: true, value: room ? room.quantity : 1 }))),
      h('div', { class: 'row', style: 'margin-top:10px' },
        h('label', { class: 'row' }, h('input', { name: 'is_active', type: 'checkbox', style: 'width:auto', checked: !room || !!room.is_active }), '啟用'),
        h('button', { class: 'primary', type: 'submit' }, room ? '儲存' : '新增房型')));
    return form;
  };
  view.replaceChildren(h('h2', {}, '房型'), ...rooms.map(roomForm), h('h3', {}, '新增房型'), roomForm(null));
}

// ── 設定 ──────────────────────────────────────────
async function showSettings() {
  const [s, notice] = await Promise.all([api('GET', '/settings'), api('GET', '/notice')]);
  const input = (name, attrs) => h('input', { name, value: s[name], ...(attrs || {}) });
  const settingsForm = h('form', { class: 'card', onsubmit: guard(async (e) => {
    e.preventDefault();
    await api('PUT', '/settings', formValues(settingsForm));
    toast('設定已儲存');
  }) },
    h('h3', { style: 'margin-top:0' }, '銀行轉帳（帳號留空則客人頁面不顯示此方式）'),
    h('div', { class: 'grid' }, field('銀行', input('bank_name')), field('分行', input('bank_branch')), field('帳號', input('bank_account')), field('戶名', input('bank_holder'))),
    h('h3', {}, 'LINE Pay 收款碼（留空則不顯示此方式）'),
    field('收款碼圖片網址（https:// 或 / 開頭）', input('linepay_qr_url')),
    h('h3', {}, '預設值與聯絡方式'),
    h('div', { class: 'grid' },
      field('連結有效時數', input('link_valid_hours', { type: 'number', min: 1 })),
      field('免費取消：入住前幾天', input('free_cancel_days', { type: 'number', min: 1 })),
      field('LINE 官方帳號', input('contact_line'))),
    field('取消方法（顯示在確認信與客人頁面）', h('textarea', { name: 'cancel_method' }, s.cancel_method)),
    h('p', {}, h('button', { class: 'primary', type: 'submit' }, '儲存設定')));
  const noticeForm = h('form', { class: 'card', onsubmit: guard(async (e) => {
    e.preventDefault();
    await api('PUT', '/notice', { body: noticeForm.elements.body.value });
    toast('訂房須知已更新（已同意的客人仍顯示當時的版本）');
  }) },
    h('h3', { style: 'margin-top:0' }, '訂房須知'),
    h('p', { class: 'muted' }, '每一段以空行分隔，段落第一行是標題。'),
    h('textarea', { name: 'body', style: 'min-height:300px' }, notice.body),
    h('p', {}, h('button', { class: 'primary', type: 'submit' }, '更新訂房須知')));
  view.replaceChildren(h('h2', {}, '設定'), settingsForm, noticeForm);
}

api('GET', '/me').then(start).catch(() => showLogin());
