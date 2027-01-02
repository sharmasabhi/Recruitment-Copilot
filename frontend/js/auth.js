const API_BASE = window.location.origin && window.location.origin !== 'null' ? window.location.origin : '';
const TOKEN_KEY = 'rc_access_token';

function getToken() {
  return localStorage.getItem(TOKEN_KEY) || '';
}

function setToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  }
}

function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (typeof FormData !== 'undefined' && options.body instanceof FormData) {
    headers.delete('Content-Type');
  } else if (typeof options.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const token = getToken();
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  let data = {};
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    const errMsg =
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.[0]?.msg || data?.message || data?.error || data?.msg || `Request failed (${response.status})`;
    const err = new Error(errMsg);
    err.status = response.status;
    err.data = data;
    throw err;
  }
  return data;
}

async function fetchCurrentSession() {
  if (!getToken()) return null;
  try {
    return await apiFetch('/api/auth/me');
  } catch (err) {
    if (err.status === 401) {
      clearToken();
      return null;
    }
    throw err;
  }
}

async function signOut() {
  try {
    if (getToken()) {
      await apiFetch('/api/auth/logout', { method: 'POST' });
    }
  } catch {
    // Clear local session regardless of network outcome.
  } finally {
    clearToken();
    window.location.replace('login.html');
  }
}

function redirectByRole(role) {
  if (role === 'admin') return 'admin.html';
  if (role === 'hr_manager') return 'hr.html';
  return 'index.html';
}

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
