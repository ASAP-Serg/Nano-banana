import { reportApiFailure } from "./errorReporter.js";

const API = "/api/v1";

/** Legacy: clear XSS-stealable tokens from older builds. */
export function clearLegacyToken() {
  try {
    localStorage.removeItem("nb_token");
    localStorage.removeItem("nb_refresh");
  } catch {
    /* ignore */
  }
}

async function request(path, { method = "GET", body, auth = true, headers = {} } = {}) {
  const opts = {
    method,
    headers: { ...headers },
    credentials: "include",
  };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${API}${path}`, opts);
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const detail = data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? JSON.stringify(detail)
          : res.statusText;
    reportApiFailure(path, res.status, message);
    const err = new Error(message || "Ошибка запроса");
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return data;
}

export const api = {
  providers: () => request("/auth/providers", { auth: false }),
  googleStartUrl: () => `${API}/auth/google/start`,
  login: (username_or_email, password, totp_code, remember_device = false) =>
    request("/auth/login", {
      method: "POST",
      body: {
        username_or_email,
        password,
        remember_device: Boolean(remember_device),
        ...(totp_code ? { totp_code } : {}),
      },
      auth: false,
    }),
  register: (username, email, password) =>
    request("/auth/register", { method: "POST", body: { username, email, password }, auth: false }),
  forgotPassword: (email) =>
    request("/auth/forgot-password", { method: "POST", body: { email }, auth: false }),
  resetPassword: (token, new_password) =>
    request("/auth/reset-password", { method: "POST", body: { token, new_password }, auth: false }),
  verifyEmail: (token) =>
    request("/auth/verify-email", { method: "POST", body: { token }, auth: false }),
  verifyEmailCode: (email, code) =>
    request("/auth/verify-email-code", { method: "POST", body: { email, code }, auth: false }),
  resendVerification: (email) =>
    request("/auth/resend-verification", { method: "POST", body: { email }, auth: false }),
  updateEmail: (email, current_password = "") =>
    request("/auth/email", { method: "POST", body: { email, current_password } }),
  deleteAccount: (payload) => request("/auth/me", { method: "DELETE", body: payload }),
  profilePending: () => request("/auth/profile/pending", { auth: false }),
  completeProfile: (username) =>
    request("/auth/profile/complete", { method: "POST", body: { username }, auth: false }),
  logout: () => request("/auth/logout", { method: "POST", auth: false }),
  me: () => request("/auth/me"),
  changePassword: (current_password, new_password) =>
    request("/auth/password", { method: "POST", body: { current_password, new_password } }),
  changeUsername: (current_password, username) =>
    request("/auth/username", { method: "POST", body: { current_password: current_password || "", username } }),
  totpBegin: () => request("/auth/totp/begin", { method: "POST" }),
  totpConfirm: (code) => request("/auth/totp/confirm", { method: "POST", body: { code } }),
  totpComplete: (code, remember_device = false) =>
    request("/auth/totp/complete", {
      method: "POST",
      body: { code, remember_device: Boolean(remember_device) },
      auth: false,
    }),
  revokeTrustedDevices: () => request("/auth/trusted-devices", { method: "DELETE" }),
  models: () => request("/images/models"),
  generate: (payload) => request("/images/generate", { method: "POST", body: payload }),
  list: (limit = 50, offset = 0) => request(`/images/list?limit=${limit}&offset=${offset}`),
  generation: (id) => request(`/images/${id}`),
  deleteGeneration: (id) => request(`/images/${id}`, { method: "DELETE" }),
  serviceStatus: (withAuth = true) => request("/images/service-status", { auth: withAuth }),
  providerStatus: (modelName) =>
    request(`/images/provider-status${modelName ? `?model_name=${encodeURIComponent(modelName)}` : ""}`),
  getKeys: () => request("/users/api-key"),
  setKey: (api_key, provider) => request("/users/api-key", { method: "PUT", body: { api_key, provider } }),
  deleteKeys: () => request("/users/api-key", { method: "DELETE" }),
  getGptPrompts: () => request("/users/gpt-prompts"),
  saveGptPrompts: (body) => request("/users/gpt-prompts", { method: "PUT", body }),
  adminUsers: (params = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.set(k, v);
    });
    const qs = q.toString();
    return request(`/admin/users${qs ? `?${qs}` : ""}`);
  },
  adminFilters: () => request("/admin/filters"),
  adminOverview: (period_days = 30) => request(`/admin/overview?period_days=${period_days}`),
  adminGenerations: (params = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.set(k, v);
    });
    return request(`/admin/generations?${q.toString()}`);
  },
  adminGrant: (id, password) =>
    request(`/admin/users/${id}/grant-admin`, { method: "POST", body: { password } }),
  adminRevoke: (id, password) =>
    request(`/admin/users/${id}/revoke-admin`, { method: "POST", body: { password } }),
  adminGrantOperator: (id, password) =>
    request(`/admin/users/${id}/grant-operator`, { method: "POST", body: { password } }),
  adminRevokeOperator: (id, password) =>
    request(`/admin/users/${id}/revoke-operator`, { method: "POST", body: { password } }),
  adminMosaicPrompts: () => request("/admin/mosaic-prompts"),
  adminSaveMosaicPrompt: (body) => request("/admin/mosaic-prompts", { method: "PUT", body }),
  adminDeactivate: (id, password) =>
    request(`/admin/users/${id}/deactivate`, { method: "POST", body: { password } }),
  adminActivate: (id, password) =>
    request(`/admin/users/${id}/activate`, { method: "POST", body: { password } }),
  adminApprove: (id, password) =>
    request(`/admin/users/${id}/approve`, { method: "POST", body: { password } }),
  adminRevokeApproval: (id, password) =>
    request(`/admin/users/${id}/revoke-approval`, { method: "POST", body: { password } }),
  adminDeleteUser: (id, password) =>
    request(`/admin/users/${id}`, { method: "DELETE", body: { password } }),
  adminGeneration: (id) => request(`/admin/generations/${id}`),
  clientErrorsRecent: (limit = 50) => request(`/client-errors/recent?limit=${limit}`),
};
