import { $, showToast } from "./ui.js";
import { loadToday, quickAdd, removeTask, toggleTask } from "./today.js";
import { openProjectEditor, openTaskEditor, renderProjectNav, renderProjectPage } from "./projects.js";
import { closeDrawer } from "./drawer.js";

const state = {
  view: "today",
  projectId: null,
};
let refreshSeq = 0;

function setActiveNav() {
  document.querySelectorAll(".nav-item").forEach((node) => node.classList.remove("is-active"));
  if (state.view === "today") document.querySelector('[data-view="today"]').classList.add("is-active");
  if (state.view === "settings") document.querySelector('[data-view="settings"]').classList.add("is-active");
}

function showView(name) {
  $("view-today").classList.toggle("hidden", name !== "today");
  $("view-project").classList.toggle("hidden", name !== "project");
  $("view-settings").classList.toggle("hidden", name !== "settings");
  $("quick-add").classList.toggle("hidden", name === "settings");
  $("btn-new-task").classList.toggle("hidden", name === "settings");
  $("progress-wrap").classList.toggle("hidden", name !== "today");
}

const handlers = {
  defaultProjectId: null,
  refresh,
  openToday,
  openProject,
  onToggle: async (task) => {
    await toggleTask(task);
    await refresh();
  },
  onOpen: (task) => openTaskEditor(task, handlers),
  onDelete: async (task) => {
    await removeTask(task, refresh);
  },
};

async function refresh() {
  const seq = ++refreshSeq;
  try {
    handlers.defaultProjectId = state.view === "project" ? state.projectId : null;
    await renderProjectNav(state.projectId, openProject);
    if (seq !== refreshSeq) return;
    if (state.view === "today") {
      await loadToday(handlers);
    } else if (state.view === "settings") {
      renderSettingsPlaceholder();
    } else if (state.view === "project") {
      await renderProjectPage(state.projectId, handlers);
    }
    if (seq !== refreshSeq) return;
    setActiveNav();
  } catch (error) {
    if (seq === refreshSeq) showToast(error.message || "加载失败");
  }
}

function renderSettingsPlaceholder() {
  $("page-title").textContent = "设置";
  $("date-label").textContent = "应用设置";
  const root = $("view-settings");
  root.replaceChildren();
  const empty = document.createElement("div");
  empty.className = "empty";
  const strong = document.createElement("strong");
  strong.textContent = "还不用配置也能用";
  const text = document.createElement("p");
  text.textContent = "手动添加任务已经可用。LLM 设置会在后续步骤接入。";
  empty.append(strong, text);
  root.append(empty);
}

function openToday() {
  state.view = "today";
  state.projectId = null;
  showView("today");
  closeSidebar();
  refresh();
}

function openProject(id) {
  state.view = "project";
  state.projectId = id;
  showView("project");
  closeSidebar();
  refresh();
}

function openSettings() {
  state.view = "settings";
  showView("settings");
  closeSidebar();
  refresh();
}

function closeSidebar() {
  $("sidebar").classList.remove("is-open");
  $("sidebar-backdrop").classList.add("hidden");
}

function bind() {
  document.querySelector('[data-view="today"]').addEventListener("click", openToday);
  document.querySelector('[data-view="settings"]').addEventListener("click", openSettings);
  $("btn-menu").addEventListener("click", () => {
    $("sidebar").classList.add("is-open");
    $("sidebar-backdrop").classList.remove("hidden");
  });
  $("sidebar-backdrop").addEventListener("click", closeSidebar);
  $("drawer-backdrop").addEventListener("click", closeDrawer);
  $("btn-new-project").addEventListener("click", () => openProjectEditor(null, handlers));
  $("btn-new-task").addEventListener("click", () => openTaskEditor(null, handlers));
  $("btn-smart").addEventListener("click", () => showToast("智能录入会在后续步骤接入"));

  $("quick-add").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("quick-title");
    const title = input.value.trim();
    if (!title) return;
    try {
      if (state.view === "project" && state.projectId) {
        const { api } = await import("./api.js");
        await api.createTask({ title, project_id: state.projectId, priority: "medium" });
      } else {
        await quickAdd(title);
        if (state.view !== "today") {
          openToday();
          input.value = "";
          return;
        }
      }
      input.value = "";
      await refresh();
    } catch (error) {
      showToast(error.message || "添加失败");
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "n" || event.key === "N") {
      const tag = document.activeElement && document.activeElement.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      event.preventDefault();
      if (state.view === "project") openTaskEditor(null, handlers);
      else $("quick-title").focus();
    }
    if (event.key === "Escape") {
      closeDrawer();
      closeSidebar();
    }
  });
}

bind();
refresh();
