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
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      window.dispatchEvent(new Event("today-left:unauthorized"));
    }
    const detail = data.detail;
    let message = "请求失败";
    if (typeof detail === "string") message = detail;
    else if (Array.isArray(detail) && detail[0] && detail[0].msg) message = detail[0].msg;
    throw new Error(message);
  }
  return data;
}

export const api = {
  authStatus: () => request("/api/auth/status"),
  rememberedLogin: () => request("/api/auth/remembered"),
  register: (payload) => request("/api/auth/register", { method: "POST", body: JSON.stringify(payload) }),
  login: (payload) => request("/api/auth/login", { method: "POST", body: JSON.stringify(payload) }),
  logout: () => request("/api/auth/logout", { method: "POST" }),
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
    if (params.unassigned) query.set("unassigned", "true");
    const suffix = query.toString() ? `?${query}` : "";
    return request(`/api/tasks${suffix}`);
  },
  createTask: (payload) => request("/api/tasks", { method: "POST", body: JSON.stringify(payload) }),
  updateTask: (id, payload) => request(`/api/tasks/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteTask: (id) => request(`/api/tasks/${id}`, { method: "DELETE" }),
  taskFiles: (id) => request(`/api/tasks/${id}/files`),
  addTaskFile: (id, path) => request(`/api/tasks/${id}/files`, { method: "POST", body: JSON.stringify({ path }) }),
  removeTaskFile: (id, fileId) => request(`/api/tasks/${id}/files/${fileId}`, { method: "DELETE" }),
  unassignedFolder: () => request("/api/weekly-report/unassigned-folder"),
  saveUnassignedFolder: (path) =>
    request("/api/weekly-report/unassigned-folder", { method: "PUT", body: JSON.stringify({ path }) }),
  restoreTask: (payload) => request("/api/tasks/restore", { method: "POST", body: JSON.stringify(payload) }),
  settings: () => request("/api/settings"),
  saveSettings: (payload) => request("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),
  aiAgents: () => request("/api/ai/agents"),
  aiAgentOptions: (harnessId) => request(`/api/ai/agent-options?harness_id=${encodeURIComponent(harnessId)}`),
  aiCancel: () => request("/api/ai/cancel", { method: "POST" }),
  desktopPrefs: () => request("/api/desktop/prefs"),
  saveDesktopPrefs: (payload) => request("/api/desktop/prefs", { method: "PUT", body: JSON.stringify(payload) }),
  petProfile: () => request("/api/desktop/pet-profile"),
  savePetProfile: (payload) => request("/api/desktop/pet-profile", { method: "PUT", body: JSON.stringify(payload) }),
  savePetProfileImage: (state, form) => request(`/api/desktop/pet-profile/images/${state}`, { method: "PUT", body: form }),
  resetPetProfile: () => request("/api/desktop/pet-profile", { method: "DELETE" }),
  extract: (payload, signal) => request("/api/extract", { method: "POST", body: JSON.stringify(payload), signal }),
  extractForm: (form, signal) => request("/api/extract", { method: "POST", body: form, signal }),
  importDraft: (payload) => request("/api/import", { method: "POST", body: JSON.stringify(payload) }),
  weeklyReportDates: (params = {}) => {
    const query = new URLSearchParams();
    if (params.start) query.set("start", params.start);
    if (params.end) query.set("end", params.end);
    if (params.only_my_commits === false) query.set("only_my_commits", "false");
    const suffix = query.toString() ? `?${query}` : "";
    return request(`/api/weekly-report/dates${suffix}`);
  },
  weeklyReportTasks: (payload) => request("/api/weekly-report/tasks", { method: "POST", body: JSON.stringify(payload) }),
  saveWeeklyReportPrompt: (payload) => request("/api/weekly-report/prompt", { method: "PUT", body: JSON.stringify(payload) }),
  generateWeeklyReport: (payload, signal) =>
    request("/api/weekly-report/generate", { method: "POST", body: JSON.stringify(payload), signal }),
};
