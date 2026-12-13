/* ========================================
   Football Stats — App Module
   Экранирование, toast-уведомления, форматирование, мобильное меню
   ======================================== */

// ─────── Экранирование HTML ───────
/**
 * Преобразует спецсимволы в HTML-сущности.
 *
 * Всё, что пришло с сервера (имя пользователя, название команды, текст ошибки),
 * выводится через шаблонные строки. Без экранирования такие данные становятся
 * HTML-разметкой: имя пользователя вида <img onerror=...> выполнялось бы
 * в браузере администратора (stored XSS).
 */
function escapeHtml(value) {
    return String(value === undefined || value === null ? '' : value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

/** Экранирование для значения атрибута (URL, title). */
function escapeAttr(value) {
    return escapeHtml(value);
}

/** Пропускает только безопасные http/https URL (защита от javascript: в href/src). */
function safeHttpUrl(value) {
    if (!value) return '';
    try {
        const u = new URL(String(value), window.location.origin);
        if (u.protocol === 'http:' || u.protocol === 'https:') {
            return u.href;
        }
    } catch {}
    return '';
}

// ─────── Toast-уведомления ───────
function showToast(message, type = 'success') {
    const icons = { success: 'check-circle', error: 'exclamation-circle', info: 'info-circle' };
    const colors = { success: '#10b981', error: '#ef4444', info: '#3b82f6' };

    const toast = document.createElement('div');
    toast.className = 'toast';

    const icon = document.createElement('i');
    icon.className = `fas fa-${icons[type] || icons.info}`;

    const text = document.createElement('span');
    // textContent, а не innerHTML: текст ошибки с сервера не должен быть разметкой.
    text.textContent = message;

    toast.appendChild(icon);
    toast.appendChild(text);
    toast.style.cssText = `
        position:fixed;top:24px;right:24px;background:${colors[type] || colors.info};
        color:#fff;padding:14px 24px;border-radius:12px;display:flex;align-items:center;
        gap:10px;font-weight:600;font-size:.95rem;box-shadow:0 8px 32px rgba(0,0,0,.4);
        z-index:9999;animation:slideIn .35s ease;font-family:'Inter',sans-serif;
    `;
    document.body.appendChild(toast);

    setTimeout(() => {
        toast.style.animation = 'slideOut .35s ease';
        setTimeout(() => toast.remove(), 350);
    }, 3500);
}

// ─────── Форматирование даты ───────
function formatDate(dateStr) {
    if (!dateStr) return '—';
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return '—';
    return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function formatDateShort(dateStr) {
    if (!dateStr) return '—';
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return '—';
    return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
}

// ─────── Логотип команды с безопасным fallback ───────
/**
 * Возвращает <img> логотипа команды. Если файла нет (или в названии есть
 * апостроф вроде "Nott'm Forest"), показывается аббревиатура вместо
 * «сломанной» картинки.
 */
function teamLogo(team, size = 20) {
    const name = escapeAttr(team);
    const abbr = escapeHtml((team || '?').substring(0, 3).toUpperCase());
    const url = encodeURI('/static/foto/logos/' + (team || '') + '.svg');
    return `<img src="${url}" alt="${name}" width="${size}" height="${size}"
        style="vertical-align:middle;margin-right:8px;object-fit:contain"
        onerror="this.replaceWith(document.createTextNode('${abbr}'))">`;
}

// ─────── Мобильное меню ───────
document.addEventListener('DOMContentLoaded', () => {
    const hamburger = document.querySelector('.hamburger');
    const navMenu = document.querySelector('.nav-menu');
    if (hamburger && navMenu) {
        hamburger.addEventListener('click', () => {
            hamburger.classList.toggle('active');
            navMenu.classList.toggle('active');
        });

        const navLinks = navMenu.querySelectorAll('a');
        navLinks.forEach(link => {
            link.addEventListener('click', () => {
                hamburger.classList.remove('active');
                navMenu.classList.remove('active');
            });
        });
    }
});

// ─────── CSS для toast-анимаций ───────
const toastStyle = document.createElement('style');
toastStyle.textContent = `
    @keyframes slideIn { from{transform:translateX(120%);opacity:0}to{transform:translateX(0);opacity:1} }
    @keyframes slideOut { from{transform:translateX(0);opacity:1}to{transform:translateX(120%);opacity:0} }
`;
document.head.appendChild(toastStyle);
