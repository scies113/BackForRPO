/* ========================================
   Football Stats — API Module
   Тонкая обёртка над fetch: единый формат ошибок,
   типизированные исключения, поддержка query-параметров.
   ======================================== */

const API_BASE = '/api';

/**
 * Ошибка обращения к API.
 *
 * Ранее транспорт выбрасывал обычный объект ({status, message}), из-за чего
 * терялся стек и не работала проверка `instanceof Error`. Теперь это
 * полноценный наследник Error с кодом и HTTP-статусом.
 */
class ApiError extends Error {
    constructor(message, status = 0, code = null) {
        super(message);
        this.name = 'ApiError';
        this.status = status;
        this.code = code;
    }
}

/** Собирает query-строку, пропуская пустые значения. */
function buildQuery(params = {}) {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
        if (value === undefined || value === null || value === '') return;
        query.set(key, value);
    });
    const qs = query.toString();
    return qs ? '?' + qs : '';
}

const API = {
    // ─────── Авторизация ───────
    async login(email, password) {
        return this._post('/login', { email, password });
    },

    async register(username, email, password) {
        return this._post('/register', { username, email, password });
    },

    async logout() {
        return this._post('/logout');
    },

    async getMe() {
        return this._get('/me');
    },

    // ─────── Матчи ───────
    /**
     * Список матчей.
     * @param {{page?:number, limit?:number, team?:string, date_from?:string,
     *          date_to?:string, upcoming?:boolean}} params
     * @returns {Promise<{data: Array, pagination: Object}>}
     */
    async getMatches(params = {}) {
        return this._get('/matches' + buildQuery(params));
    },

    async getMatch(id) {
        return this._get(`/matches/${id}`);
    },

    async createMatch(data) {
        return this._post('/matches', data);
    },

    async updateMatch(id, data) {
        return this._put(`/matches/${id}`, data);
    },

    async deleteMatch(id) {
        return this._delete(`/matches/${id}`);
    },

    // ─────── Прогнозы ИИ ───────
    async getPrediction(matchId) {
        return this._post(`/predict/${matchId}`);
    },

    async getAnalysisLineups(matchId) {
        return this._get(`/matches/${matchId}/analysis`);
    },

    async comparePredictions(matchId, scenario) {
        return this._post(`/matches/${matchId}/analysis`, scenario);
    },

    // ─────── Аудит ───────
    async getAuditLogs(params = {}) {
        return this._get('/audit' + buildQuery(params));
    },

    // ─────── Новости АПЛ ───────
    async getNews(params = {}) {
        return this._get('/news' + buildQuery(params));
    },

    async getNewsById(id) {
        return this._get(`/news/${id}`);
    },

    async getMatchNews(matchId, params = {}) {
        return this._get(`/matches/${matchId}/news` + buildQuery(params));
    },

    async createNews(data) {
        return this._post('/news', data);
    },

    async pinNews(id, isPinned) {
        const body = typeof isPinned === 'boolean' ? { is_pinned: isPinned } : undefined;
        return this._patch(`/news/${id}/pin`, body);
    },

    async deleteNews(id) {
        return this._delete(`/news/${id}`);
    },

    async syncNews() {
        return this._post('/news/sync');
    },

    // ─────── Telegram-бот (АПЛ) ───────
    async getTelegramStatus() {
        return this._get('/telegram/status');
    },

    async createTelegramLinkToken() {
        return this._post('/telegram/link-token');
    },

    async sendTelegramDigest(force = true) {
        return this._post('/telegram/digest', { force });
    },

    async announceMatchInTelegram(matchId) {
        return this._post(`/telegram/announce/${matchId}`);
    },

    // ─────── Внутренние методы ───────
    async _get(path) {
        return this._request('GET', path);
    },

    async _post(path, body) {
        return this._request('POST', path, body);
    },

    async _put(path, body) {
        return this._request('PUT', path, body);
    },

    async _patch(path, body) {
        return this._request('PATCH', path, body);
    },

    async _delete(path) {
        return this._request('DELETE', path);
    },

    async _request(method, path, body) {
        const opts = {
            method,
            headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
            credentials: 'include',   // cookie с токеном отправляется автоматически
        };
        if (body !== undefined) {
            opts.body = JSON.stringify(body);
        }

        let res;
        try {
            res = await fetch(API_BASE + path, opts);
        } catch (networkError) {
            throw new ApiError('Сервер недоступен. Проверьте соединение.', 0, 'NETWORK_ERROR');
        }

        const data = await res.json().catch(() => null);

        if (!res.ok) {
            // Бэкенд отвечает единым форматом {code, message, details, status}.
            const message = (data && (data.message || data.error)) || `Ошибка ${res.status}`;
            const details = data && data.details ? ` (${data.details})` : '';
            throw new ApiError(message + details, res.status, data ? data.code : null);
        }
        return data;
    },
};
