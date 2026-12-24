// 只處理瀏覽器端必要的互動；篩選、抽選與資料都由 Python 處理。
const modal = document.getElementById('modal');
const toast = document.getElementById('toast');
let toastTimer;

function showToast(message) {
    toast.textContent = message;
    // 彈窗位於最上層，提示要放進彈窗內才看得到
    (modal.open ? modal : document.body).append(toast);
    toast.style.display = 'block';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.style.display = 'none'; }, 2600);
}

document.addEventListener('toast', e => showToast(e.detail.value));
// 表單錯誤顯示在按鈕上方，其他錯誤用提示
document.addEventListener('failure', e => {
    const slot = e.target.querySelector?.('[data-error]');
    if (!slot) return showToast(e.detail.value);
    slot.textContent = e.detail.value;
    slot.hidden = false;
    e.target.querySelector('input:not([type=range]), textarea')?.focus();
});
document.addEventListener('close-modal', () => modal.close());
document.addEventListener('htmx:sendError', () => showToast('連線失敗，請稍後再試'));

document.addEventListener('htmx:afterSwap', e => {
    if (e.detail.target.id !== 'modalBody') return;
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
});

document.addEventListener('input', e => {
    const label = document.getElementById(e.target.dataset.output);
    if (label) label.textContent = e.target.value;
});

document.addEventListener('click', e => {
    if (e.target.closest('[data-skip-spin]')) e.target.closest('.spin').classList.add('done');
    // 點擊彈窗外側即可關閉
    if (e.target === modal) modal.close();
    // 手機版展開或收合篩選面板
    const toggle = e.target.closest('.filter-toggle');
    if (toggle) {
        const open = document.getElementById('filterPanel').classList.toggle('open');
        toggle.setAttribute('aria-expanded', open);
    }
});

if (toast.dataset.message) showToast(toast.dataset.message);
