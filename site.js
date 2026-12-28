// 點 LINE 圖示或「加入 LINE 好友」開啟 QR Code 視窗
const lineModal = document.getElementById('line-modal');
const lineButtons = document.querySelectorAll('.float-line, [data-line-modal]');

if (lineModal) {
  lineButtons.forEach((button) => button.addEventListener('click', () => lineModal.showModal()));
  // 點視窗外的暗色區域關閉
  lineModal.addEventListener('click', (e) => {
    const box = lineModal.getBoundingClientRect();
    const inside = e.clientX >= box.left && e.clientX <= box.right && e.clientY >= box.top && e.clientY <= box.bottom;
    if (!inside) lineModal.close();
  });
}

// 房型頁：點縮圖切換上方的大圖
document.querySelectorAll('.room-gallery').forEach((gallery) => {
  const cover = gallery.querySelector('.room-cover');
  const thumbs = gallery.querySelectorAll('.room-thumb');
  thumbs.forEach((thumb) => thumb.addEventListener('click', () => {
    cover.src = thumb.dataset.src;
    thumbs.forEach((t) => t.removeAttribute('aria-current'));
    thumb.setAttribute('aria-current', 'true');
  }));
});

// 房型頁（手機版）：切換列一次顯示一種房型；桌機版四種並排，不受影響
const roomTabs = document.querySelectorAll('.room-tabs [role="tab"]');
const roomList = document.querySelector('.rooms');
if (roomTabs.length && roomList) {
  const showRoom = (tab) => {
    roomTabs.forEach((t) => t.setAttribute('aria-selected', String(t === tab)));
    roomList.querySelectorAll('.room').forEach((room) => {
      room.classList.toggle('is-active', room.id === tab.getAttribute('aria-controls'));
    });
  };
  roomList.classList.add('tabbed');
  showRoom(roomTabs[0]);
  roomTabs.forEach((tab) => tab.addEventListener('click', () => {
    showRoom(tab);
    // 已經往下捲的話，回到切換列的位置，從新房型的照片開始看
    const main = document.querySelector('main');
    const bar = tab.parentElement;
    // 切換列固定在頂端時自己的位置會變，所以用房型列表的位置來算
    const listTop = main.scrollTop + roomList.getBoundingClientRect().top - main.getBoundingClientRect().top;
    const target = listTop - bar.offsetHeight - 16;
    if (main.scrollTop > target) main.scrollTop = target;
  }));
}

// 浮動聯絡視窗
// ・點把手：收到畫面右側／展開
// ・拖把手：上下移動，放開後記住位置
// ・沒拖過時：若會蓋到標了 data-float-avoid 的元素（右下角的 logo），自動往上讓開
// 收合狀態與位置存在 sessionStorage，換頁後維持，關掉分頁才恢復預設
const floatBox = document.querySelector('.float-contact');
const floatToggle = floatBox && floatBox.querySelector('.float-toggle');
if (floatToggle) {
  const floatItems = floatBox.querySelector('.float-items');
  const GAP = 8;
  const store = {
    get(key) { try { return sessionStorage.getItem(key); } catch (e) { return null; } },
    set(key, value) { try { sessionStorage.setItem(key, value); } catch (e) {} },
  };

  let shift = 0;          // 目前往上移動的距離（px）
  let userShift = null;   // 訪客拖過之後的位置；null 表示還沒拖過
  const savedShift = store.get('floatShift');
  if (savedShift !== null && !Number.isNaN(Number(savedShift))) userShift = Number(savedShift);

  // 不含位移時視窗在畫面上的位置，以及可移動的上下限
  const metrics = () => {
    const style = getComputedStyle(floatBox);
    const baseBottom = window.innerHeight - parseFloat(style.bottom);
    const baseTop = baseBottom - floatBox.offsetHeight;
    const collapsed = floatBox.classList.contains('is-collapsed');
    const left = collapsed
      ? window.innerWidth - floatToggle.offsetWidth
      : window.innerWidth - parseFloat(style.right) - floatBox.offsetWidth;
    const main = document.querySelector('main');
    const footer = document.querySelector('.site-footer');
    const ceiling = (main ? main.getBoundingClientRect().top : 0) + GAP;
    const floor = (footer ? footer.getBoundingClientRect().top : window.innerHeight) - GAP;
    return { baseTop, baseBottom, left, max: Math.max(0, baseTop - ceiling), min: Math.min(0, baseBottom - floor) };
  };
  const clamp = (value, m) => Math.min(m.max, Math.max(m.min, value));

  const applyShift = (value) => {
    shift = value;
    floatBox.style.setProperty('--float-shift', `${-value}px`);
  };

  // 自動讓開：只看預設位置會不會蓋到，需要時把視窗底部推到該元素上方
  const autoShift = (m) => {
    let needed = 0;
    document.querySelectorAll('[data-float-avoid]').forEach((el) => {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const overlapsX = r.right > m.left - GAP && r.left < window.innerWidth;
      const overlapsY = r.bottom > m.baseTop - GAP && r.top < m.baseBottom + GAP;
      if (overlapsX && overlapsY) needed = Math.max(needed, m.baseBottom - (r.top - GAP));
    });
    return needed;
  };

  let dragging = false;
  let queued = false;
  const reposition = () => {
    queued = false;
    if (dragging) return;
    const m = metrics();
    applyShift(clamp(userShift !== null ? userShift : autoShift(m), m));
  };
  const queueReposition = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(reposition);
  };

  const setCollapsed = (collapsed) => {
    floatBox.classList.toggle('is-collapsed', collapsed);
    floatItems.inert = collapsed;
    floatToggle.setAttribute('aria-expanded', String(!collapsed));
    floatToggle.setAttribute('aria-label', collapsed ? '展開聯絡視窗' : '收合聯絡視窗');
  };
  setCollapsed(store.get('floatCollapsed') === '1');
  reposition();

  // 拖曳：移動超過 5px 才算拖，否則當成點擊
  let start = null;
  let justDragged = false;
  floatToggle.addEventListener('pointerdown', (event) => {
    if (event.button) return;
    start = { y: event.clientY, shift, id: event.pointerId };
    justDragged = false;
    floatToggle.setPointerCapture(event.pointerId);
  });
  floatToggle.addEventListener('pointermove', (event) => {
    if (!start || event.pointerId !== start.id) return;
    const dy = event.clientY - start.y;
    if (!dragging && Math.abs(dy) < 5) return;
    dragging = true;
    floatBox.classList.add('is-dragging');
    applyShift(clamp(start.shift - dy, metrics()));
  });
  const endDrag = (event) => {
    if (!start || event.pointerId !== start.id) return;
    if (dragging) {
      userShift = shift;
      store.set('floatShift', String(shift));
      justDragged = true;
      dragging = false;
      floatBox.classList.remove('is-dragging');
    }
    start = null;
  };
  floatToggle.addEventListener('pointerup', endDrag);
  floatToggle.addEventListener('pointercancel', endDrag);

  floatToggle.addEventListener('click', () => {
    if (justDragged) { justDragged = false; return; }
    const collapsed = !floatBox.classList.contains('is-collapsed');
    setCollapsed(collapsed);
    store.set('floatCollapsed', collapsed ? '1' : '0');
    queueReposition();
  });

  document.addEventListener('scroll', queueReposition, { capture: true, passive: true });
  window.addEventListener('resize', queueReposition);
  window.addEventListener('load', queueReposition);
}

// tripla 訂房：它的日期／人數搜尋列預設會浮在頁面正中央蓋住內容。
// 訂房頁有 #tripla-slot，搜尋列出現後搬進去；其他頁面沒有 slot，由 style.css 隱藏。
const triplaSlot = document.getElementById('tripla-slot');
if (triplaSlot) {
  const adoptTriplaBar = () => {
    const bar = document.querySelector('body > #tripla-searching-app');
    if (bar) triplaSlot.appendChild(bar);
  };
  new MutationObserver(adoptTriplaBar).observe(document.body, { childList: true });
  adoptTriplaBar();
}
