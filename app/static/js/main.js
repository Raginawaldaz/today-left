import { api } from "./api.js";
import { $, clear, el, showToast } from "./ui.js";
import { loadToday, quickAdd, removeTask, toggleTask } from "./today.js";

const state = {
  view: "today",
  projectId: null,
  laterOpen: false,
};

function setActiveNav() {
  document.querySelectorAll(".nav-item, .project-link").forEach((node) => node.classList.remove("is-active"));
  if (state.view === "today") document.querySelector('[data-view="today"]').classList.add("is-active");
  if (state.view === "settings") document.querySelector('[data-view="settings"]').classList.add("is-active");
  if (state.view === "project") {
    const link = document.querySelector(`.project-link[data-id="${state.projectId}"]`);
    if (link) link.classList.add("is-active");
  }
}

function showView(name) {
  $("view-today").classList.toggle("hidden", name !== "today");
  $("view-project").classList.toggle("hidden", name !== "project");
  $("view-settings").classList.toggle("hidden", name !== "settings");
  $("quick-add").classList.toggle("hidden", name === "settings");
  $("progress-wrap").classList.toggle("hidden", name !== "today");
}

async function refreshProjects() {
  const projects = await api.projects();
  const nav = $("project-nav");
  clear(nav);
  if (!projects.length) {
    nav.append(el("p", { className: "muted", text: "还没有项目" }));
    return projects;
  }
  for (const project of projects) {
    const button = el("button", {
      className: "project-link",
      type: "button",
      "data-id": String(project.id),
    }, [
      el("span", { text: project.name }),
      el("span", { className: "project-count", text: String(project.open_count) }),
    ]);
    button.addEventListener("click", () => openProject(project.id));
    nav.append(button);
  }
  return projects;
}

async function refresh() {
  try {
    await refreshProjects();
    if (state.view === "today") {
      await loadToday(todayHandlers);
    } else if (state.view === "settings") {
      renderSettingsPlaceholder();
    } else if (state.view === "project") {
      renderProjectPlaceholder();
    }
    setActiveNav();
  } catch (error) {
    showToast(error.message || "加载失败");
  }
}

const todayHandlers = {
  onToggle: async (task) => {
    await toggleTask(task);
    await refresh();
  },
  onOpen: (task) => {
    showToast("任务编辑会在下一步接入");
  },
  onDelete: async (task) => {
    await removeTask(task, refresh);
  },
};

function renderProjectPlaceholder() {
  $("page-title").textContent = "项目";
  $("date-label").textContent = "项目详情";
  const root = $("view-project");
  clear(root);
  root.append(el("div", { className: "empty" }, [
    el("strong", { text: "项目页即将完成" }),
    el("p", { text: "这一版先保证今日清单可用。" }),
  ]));
}

function renderSettingsPlaceholder() {
  $("page-title").textContent = "设置";
  $("date-label").textContent = "应用设置";
  const root = $("view-settings");
  clear(root);
  root.append(el("div", { className: "empty" }, [
    el("strong", { text: "还不用配置也能用" }),
    el("p", { text: "手动添加任务已经可用。LLM 设置会在后续步骤接入。" }),
  ]));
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
  $("btn-new-project").addEventListener("click", () => showToast("新建项目会在下一步接入"));
  $("btn-smart").addEventListener("click", () => showToast("智能录入会在后续步骤接入"));

  $("quick-add").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("quick-title");
    const title = input.value.trim();
    if (!title) return;
    try {
      await quickAdd(title);
      input.value = "";
      if (state.view !== "today") openToday();
      else await refresh();
    } catch (error) {
      showToast(error.message || "添加失败");
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "n" || event.key === "N") {
      const tag = document.activeElement && document.activeElement.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      event.preventDefault();
      $("quick-title").focus();
    }
    if (event.key === "Escape") closeSidebar();
  });
}

bind();
refresh();
