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

// 浮動聯絡視窗：點箭頭收到畫面右側，再點一次展開；換頁後維持同樣狀態
const floatBox = document.querySelector('.float-contact');
const floatToggle = floatBox && floatBox.querySelector('.float-toggle');
if (floatToggle) {
  const floatItems = floatBox.querySelector('.float-items');
  const setCollapsed = (collapsed) => {
    floatBox.classList.toggle('is-collapsed', collapsed);
    floatItems.inert = collapsed;
    floatToggle.setAttribute('aria-expanded', String(!collapsed));
    floatToggle.setAttribute('aria-label', collapsed ? '展開聯絡視窗' : '收合聯絡視窗');
  };
  let saved = false;
  try { saved = sessionStorage.getItem('floatCollapsed') === '1'; } catch (e) {}
  setCollapsed(saved);
  floatToggle.addEventListener('click', () => {
    const collapsed = !floatBox.classList.contains('is-collapsed');
    setCollapsed(collapsed);
    try { sessionStorage.setItem('floatCollapsed', collapsed ? '1' : '0'); } catch (e) {}
  });
}
