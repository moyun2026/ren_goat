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
