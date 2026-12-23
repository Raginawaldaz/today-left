const HEADERS = { "X-Today-Left": "1" };

async function request(path, options = {}) {
  const headers = { ...HEADERS, ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, { ...options, headers });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === "string" ? detail : "请求失败";
    throw new Error(message);
  }
  return data;
}

export const api = {
  today: () => request("/api/today"),
  projects: (includeArchived = false) =>
    request(`/api/projects?include_archived=${includeArchived ? "true" : "false"}`),
  createProject: (payload) => request("/api/projects", { method: "POST", body: JSON.stringify(payload) }),
  updateProject: (id, payload) => request(`/api/projects/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteProject: (id) => request(`/api/projects/${id}`, { method: "DELETE" }),
  tasks: (params = {}) => {
    const query = new URLSearchParams();
    if (params.project_id != null) query.set("project_id", String(params.project_id));
    if (params.status) query.set("status", params.status);
    const suffix = query.toString() ? `?${query}` : "";
    return request(`/api/tasks${suffix}`);
  },
  createTask: (payload) => request("/api/tasks", { method: "POST", body: JSON.stringify(payload) }),
  updateTask: (id, payload) => request(`/api/tasks/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteTask: (id) => request(`/api/tasks/${id}`, { method: "DELETE" }),
  restoreTask: (payload) => request("/api/tasks/restore", { method: "POST", body: JSON.stringify(payload) }),
  settings: () => request("/api/settings"),
  saveSettings: (payload) => request("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),
  extract: (payload, signal) => request("/api/extract", { method: "POST", body: JSON.stringify(payload), signal }),
  extractForm: (form, signal) => request("/api/extract", { method: "POST", body: form, signal }),
  importDraft: (payload) => request("/api/import", { method: "POST", body: JSON.stringify(payload) }),
};
