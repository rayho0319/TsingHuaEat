// 只處理瀏覽器端必要的互動；篩選、抽選與資料都由 Python 處理。
const modal = document.getElementById('modal');
const toast = document.getElementById('toast');
const messages = JSON.parse(document.body.dataset.messages); // 目前語言的提示文字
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
    e.target.querySelector('input:not([type=range], [type=radio]), textarea')?.focus();
});
document.addEventListener('close-modal', () => modal.close());
document.addEventListener('htmx:sendError', e => {
    const language = e.target.closest?.('.language');
    if (language) language.dataset.lang = language.dataset.lang === 'en' ? 'zh' : 'en'; // 沒換成功，滑回原本的語言
    // 房間的定時同步失敗時不提示，下次會再試
    if (!e.detail.requestConfig?.path.endsWith('/live')) showToast(messages.offline);
});

function openModal(e) {
    if (e.detail.target.id !== 'modalBody') return;
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
}
document.addEventListener('htmx:afterSwap', openModal);
document.addEventListener('htmx:oobAfterSwap', openModal); // 房間的轉盤由同步片段帶入

// 刪除、關閉房間等操作先用網站的視窗詢問：第一行是標題，其餘是說明
const confirmation = document.getElementById('confirm');
document.addEventListener('htmx:confirm', e => {
    // 詢問時暫停房間同步，避免按鈕被換掉
    if (confirmation.open && e.detail.path.endsWith('/live')) return e.preventDefault();
    if (!e.detail.question) return;
    e.preventDefault();
    const [title, ...text] = e.detail.question.split('\n');
    document.getElementById('confirmTitle').textContent = title;
    document.getElementById('confirmText').textContent = text.join('\n');
    document.getElementById('confirmYes').textContent = e.detail.elt.textContent;
    confirmation.returnValue = ''; // 按 Esc 或點外側都算取消
    confirmation.onclose = () => { if (confirmation.returnValue) e.detail.issueRequest(true); };
    confirmation.showModal();
});

// 分享房間連結：支援的裝置開啟系統分享選單，其他用複製
for (const button of document.querySelectorAll('[data-share]')) button.hidden = !navigator.share;
document.addEventListener('click', async e => {
    const button = e.target.closest('[data-share], [data-copy]');
    if (!button) return;
    try {
        if (button.dataset.share) {
            await navigator.share({ title: messages.title, text: messages.invite, url: button.dataset.share });
        } else {
            await navigator.clipboard.writeText(button.dataset.copy);
            showToast(messages.copied);
        }
    } catch (error) {
        if (error.name !== 'AbortError') showToast(button.closest('.friend-codes') ? messages.copyFailed : messages.shareFailed);
    }
});

// 儲存條件：選擇覆蓋時不需要名稱
document.addEventListener('change', e => {
    if (e.target.id !== 'saveTarget') return;
    const fields = document.getElementById('newFilter');
    fields.hidden = fields.disabled = e.target.value !== '';
});

// 好友代碼：自動轉大寫並加上中間的「-」
document.addEventListener('input', e => {
    const field = e.target;
    if (field.id !== 'friendCode' || e.isComposing || field.selectionStart !== field.value.length) return;
    const letters = field.value.toUpperCase().replace(/[^A-Z]/g, '').slice(0, 6);
    field.value = letters.length > 3 ? `${letters.slice(0, 3)}-${letters.slice(3)}` : letters;
});

// 更新評價：評分或評論有改變才能送出
document.addEventListener('input', e => {
    const form = e.target.closest('[data-needs-change]');
    if (!form) return;
    form.querySelector('button').disabled = [...form.querySelectorAll('input, textarea')]
        .every(field => field.type === 'radio' ? field.checked === field.defaultChecked
            : field.value.trim() === field.defaultValue.trim());
});

document.addEventListener('input', e => {
    const label = document.getElementById(e.target.dataset.output);
    if (!label) return;
    // 分級滑桿顯示文字，其他滑桿顯示數字
    label.textContent = e.target.dataset.labels?.split('|')[e.target.value] ?? e.target.value;
    if (e.target.dataset.labels) e.target.setAttribute('aria-valuetext', label.textContent);
});

// 兩端點滑桿：端點至少隔一格，並更新文字與選到的格子
function showRange(range) {
    const [low, high] = range.querySelectorAll('input');
    const text = JSON.parse(range.dataset.labels)[`${low.value},${high.value}`];
    range.style.setProperty('--low', low.value);
    range.style.setProperty('--high', high.value);
    range.querySelector('output').textContent = text;
    for (const end of [low, high]) end.setAttribute('aria-valuetext', text);
    for (const bands of range.querySelectorAll('.bands')) {
        [...bands.children].forEach((band, i) => band.classList.toggle('in', i >= low.value && i < high.value));
    }
}

document.addEventListener('input', e => {
    const range = e.target.closest('.range');
    if (!range) return;
    const [low, high] = range.querySelectorAll('input');
    if (e.target === low) low.value = Math.min(low.value, high.value - 1);
    else high.value = Math.max(high.value, +low.value + 1);
    showRange(range);
});

// 點軌道時移動較近的端點，讓點到的那一格成為範圍的邊緣
document.addEventListener('click', e => {
    if (!e.target.matches('.range-track')) return;
    const [low, high] = e.target.querySelectorAll('input');
    if (low.matches(':disabled')) return;
    const box = e.target.getBoundingClientRect();
    const at = Math.min(Math.max((e.clientX - box.left) / box.width, 0), .999) * low.max;
    const first = Math.abs(at - low.value) <= Math.abs(at - high.value);
    const end = first ? low : high;
    end.value = Math.floor(at) + (first ? 0 : 1);
    showRange(e.target.closest('.range'));
    end.dispatchEvent(new Event('change', { bubbles: true }));
});

// 依距離加權：使用者勾選後才取得位置，並只附在抽選請求的內容中
const nearby = document.getElementById('nearby');
let position = null;
let locating = false;

function locate() {
    return new Promise(resolve => {
        const fail = error => {
            position = null;
            nearby.checked = false;
            sessionStorage.removeItem('nearby');
            showToast(!isSecureContext ? messages.needsHttps
                : error?.code === 1 ? messages.noPermission : messages.noLocation);
            resolve();
        };
        if (!isSecureContext || !navigator.geolocation) return fail();
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => { position = coords; resolve(); }, fail, { timeout: 8000, maximumAge: 60000 });
    });
}

if (nearby) {
    nearby.checked = sessionStorage.getItem('nearby') === '1';
    nearby.addEventListener('change', () => {
        position = null;
        if (!nearby.checked) return sessionStorage.removeItem('nearby');
        sessionStorage.setItem('nearby', '1');
        locate();
    });
}

document.addEventListener('htmx:confirm', async e => {
    if (!nearby?.checked || !e.detail.path.startsWith('/pick')) return;
    e.preventDefault();
    if (locating) return;
    locating = true;
    await locate();
    locating = false;
    e.detail.issueRequest();
});

document.addEventListener('htmx:configRequest', e => {
    if (!nearby?.checked || !position || !e.detail.path.startsWith('/pick')) return;
    e.detail.parameters.latitude = position.latitude.toFixed(4);
    e.detail.parameters.longitude = position.longitude.toFixed(4);
});

document.addEventListener('click', e => {
    // 先把反白滑到另一個語言，伺服器記住選擇後會重新載入頁面
    const language = e.target.closest('.language');
    if (language) language.dataset.lang = language.dataset.other;
    if (e.target.closest('[data-clear]')) sessionStorage.removeItem('nearby');
    if (e.target.closest('[data-skip-spin]')) e.target.closest('.spin').classList.add('done');
    // 點擊彈窗外側即可關閉
    if (e.target === modal || e.target === confirmation) e.target.close();
    // 手機版展開或收合篩選面板
    const toggle = e.target.closest('.filter-toggle');
    if (toggle) {
        const open = document.getElementById('filterPanel').classList.toggle('open');
        toggle.setAttribute('aria-expanded', open);
    }
});

if (toast.dataset.message) showToast(toast.dataset.message);
