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
    if (!label) return;
    // 分級滑桿顯示文字，其他滑桿顯示數字
    label.textContent = e.target.dataset.labels?.split('|')[e.target.value] ?? e.target.value;
    if (e.target.dataset.labels) e.target.setAttribute('aria-valuetext', label.textContent);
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
            showToast(!isSecureContext ? '定位需要 HTTPS 網址，這次不計算距離'
                : error?.code === 1 ? '沒有定位權限，這次不計算距離' : '目前無法定位，這次不計算距離');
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

// 密碼不會離開瀏覽器：先用 PBKDF2 算出金鑰，只送出金鑰
const authKeys = new WeakMap();

async function deriveKey(username, password) {
    const bytes = text => new TextEncoder().encode(text);
    const secret = await crypto.subtle.importKey('raw', bytes(password), 'PBKDF2', false, ['deriveBits']);
    const bits = await crypto.subtle.deriveBits(
        { name: 'PBKDF2', hash: 'SHA-256', salt: bytes(`tsinghua-eat:${username.trim()}`), iterations: 600000 }, secret, 256);
    return Array.from(new Uint8Array(bits), byte => byte.toString(16).padStart(2, '0')).join('');
}

document.addEventListener('htmx:confirm', async e => {
    if (!e.target.matches('[data-auth]')) return;
    e.preventDefault();
    const fail = value => e.target.dispatchEvent(new CustomEvent('failure', { bubbles: true, detail: { value } }));
    if (!isSecureContext) return fail('登入需要 HTTPS 網址');
    const { username, password } = e.target.elements;
    authKeys.set(e.target, await deriveKey(username.value, password.value));
    e.detail.issueRequest();
});

document.addEventListener('htmx:configRequest', e => {
    if (authKeys.has(e.target)) e.detail.parameters.password = authKeys.get(e.target);
});

document.addEventListener('click', e => {
    if (e.target.closest('[data-clear]')) sessionStorage.removeItem('nearby');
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
