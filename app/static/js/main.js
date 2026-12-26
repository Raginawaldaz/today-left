import { $, localTodayIso, showToast } from "./ui.js";
import { api } from "./api.js";
import { bindAuth, hideAuthScreen, showAuthScreen } from "./auth.js";
import { loadToday, quickAdd, removeTask, toggleTask } from "./today.js";
import { openProjectEditor, openTaskEditor, renderProjectNav, renderProjectPage, renderUnassignedPage } from "./projects.js";
import { closeDrawer } from "./drawer.js";
import { renderSettingsPage } from "./settings.js";
import { openSmartDrawer, receiveSmartDrop } from "./smart.js";
import { renderWeeklyReportPage, resetWeeklyReportPage } from "./weekly.js";

const state = {
  view: "today",
  projectId: null,
  loggedIn: false,
};
let refreshSeq = 0;
let bound = false;

function setActiveNav() {
  document.querySelectorAll(".nav-item").forEach((node) => node.classList.remove("is-active"));
  if (state.view === "today") document.querySelector('[data-view="today"]').classList.add("is-active");
  if (state.view === "weekly") document.querySelector('[data-view="weekly"]').classList.add("is-active");
  if (state.view === "settings") document.querySelector('[data-view="settings"]').classList.add("is-active");
}

function showView(name) {
  $("view-today").classList.toggle("hidden", name !== "today");
  $("view-weekly").classList.toggle("hidden", name !== "weekly");
  $("view-project").classList.toggle("hidden", name !== "project" && name !== "unassigned");
  $("view-settings").classList.toggle("hidden", name !== "settings");
  const hideComposer = name === "settings" || name === "weekly";
  $("quick-add").classList.toggle("hidden", hideComposer);
  $("btn-new-task").classList.toggle("hidden", hideComposer);
  $("btn-smart").classList.toggle("hidden", name === "weekly");
  $("progress-wrap").classList.toggle("hidden", name !== "today");
}

const handlers = {
  defaultProjectId: null,
  refresh,
  openToday,
  openWeekly,
  openProject,
  openSettings,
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
  if (!state.loggedIn) return;
  const seq = ++refreshSeq;
  try {
    handlers.defaultProjectId = state.view === "project" ? state.projectId : null;
    const nav = await renderProjectNav(state.projectId, openProject, {
      unassignedActive: state.view === "unassigned",
      onOpenUnassigned: openUnassigned,
    });
    if (seq !== refreshSeq) return;
    if (state.view === "unassigned" && !nav.hasUnassigned) {
      openToday();
      return;
    }
    if (state.view === "today") {
      await loadToday(handlers);
    } else if (state.view === "weekly") {
      await renderWeeklyReportPage();
    } else if (state.view === "settings") {
      await renderSettingsPage();
    } else if (state.view === "project") {
      await renderProjectPage(state.projectId, handlers);
    } else if (state.view === "unassigned") {
      await renderUnassignedPage(handlers);
    }
    if (seq !== refreshSeq) return;
    setActiveNav();
  } catch (error) {
    if (seq === refreshSeq) showToast(error.message || "加载失败");
  }
}

function openToday() {
  state.view = "today";
  state.projectId = null;
  showView("today");
  closeSidebar();
  refresh();
}

function openWeekly() {
  state.view = "weekly";
  state.projectId = null;
  showView("weekly");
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

function openUnassigned() {
  state.view = "unassigned";
  state.projectId = null;
  showView("unassigned");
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

function clearWorkspace() {
  $("project-nav").replaceChildren();
  $("view-today").replaceChildren();
  $("view-weekly").replaceChildren();
  $("view-project").replaceChildren();
  $("view-settings").replaceChildren();
  resetWeeklyReportPage();
}

function resetQuickDue() {
  $("quick-due").value = localTodayIso();
  const dueTime = $("quick-due-time");
  if (dueTime) dueTime.value = "";
}

async function enterApp(status) {
  state.loggedIn = true;
  state.view = "today";
  state.projectId = null;
  hideAuthScreen(status.username);
  resetQuickDue();
  showView("today");
  if (!bound) {
    bind();
    bound = true;
  }
  await refresh();
}

async function leaveApp(hasAccounts = true) {
  state.loggedIn = false;
  closeDrawer();
  closeSidebar();
  clearWorkspace();
  await showAuthScreen(hasAccounts);
}

function bind() {
  document.querySelector('[data-view="today"]').addEventListener("click", openToday);
  document.querySelector('[data-view="weekly"]').addEventListener("click", openWeekly);
  document.querySelector('[data-view="settings"]').addEventListener("click", openSettings);
  $("btn-menu").addEventListener("click", () => {
    $("sidebar").classList.add("is-open");
    $("sidebar-backdrop").classList.remove("hidden");
  });
  $("sidebar-backdrop").addEventListener("click", closeSidebar);
  $("drawer-backdrop").addEventListener("click", closeDrawer);
  $("btn-new-project").addEventListener("click", () => openProjectEditor(null, handlers));
  $("btn-new-task").addEventListener("click", () => openTaskEditor(null, handlers));
  $("btn-smart").addEventListener("click", () => openSmartDrawer(handlers));
  window.__todayLeftHandlers = handlers;
  window.todayLeftReceiveDrop = (payload) => {
    if (!state.loggedIn) return;
    receiveSmartDrop(payload || {}).catch((error) => {
      showToast(error.message || "无法打开智能录入");
    });
  };
  $("btn-logout").addEventListener("click", async () => {
    try {
      await api.logout();
    } catch (error) {
      showToast(error.message || "退出失败");
    }
    const status = await api.authStatus().catch(() => ({ has_accounts: true }));
    await leaveApp(Boolean(status.has_accounts));
  });

  $("quick-add").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("quick-title");
    const title = input.value.trim();
    const dueDate = $("quick-due").value;
    const dueTime = $("quick-due-time") ? $("quick-due-time").value : "";
    if (!title) return;
    try {
      if (state.view === "project" && state.projectId) {
        const payload = { title, project_id: state.projectId, priority: "medium" };
        if (dueDate) payload.due_date = dueDate;
        if (dueDate && dueTime) payload.due_time = dueTime;
        await api.createTask(payload);
      } else {
        await quickAdd(title, dueDate, dueTime);
        if (state.view !== "today" && state.view !== "unassigned") {
          openToday();
          input.value = "";
          resetQuickDue();
          return;
        }
      }
      input.value = "";
      resetQuickDue();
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
      if (state.view === "project" || state.view === "unassigned") openTaskEditor(null, handlers);
      else $("quick-title").focus();
    }
    if (event.key === "Escape") {
      closeDrawer();
      closeSidebar();
    }
  });
}

async function boot() {
  bindAuth(enterApp);
  window.addEventListener("focus", () => {
    if (state.loggedIn) refresh();
  });
  window.addEventListener("today-left:unauthorized", async () => {
    if (!state.loggedIn) return;
    const status = await api.authStatus().catch(() => ({ has_accounts: true }));
    await leaveApp(Boolean(status.has_accounts));
  });
  try {
    const status = await api.authStatus();
    if (status.logged_in) {
      await enterApp(status);
      return;
    }
    await showAuthScreen(Boolean(status.has_accounts));
  } catch (error) {
    await showAuthScreen(true);
    showToast(error.message || "无法检查登录状态");
  }
}

boot();
