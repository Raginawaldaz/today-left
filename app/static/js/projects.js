import { api } from "./api.js";
import { $, clear, el, formatStampDate, showToast } from "./ui.js";
import { renderTask } from "./today.js";
import { closeDrawer, field, openDrawer } from "./drawer.js";

export async function renderProjectNav(activeId, onOpen, options = {}) {
  const projects = await api.projects();
  const archived = (await api.projects(true)).filter((item) => item.archived);
  const unassigned = await api.tasks({ unassigned: true });
  const hasUnassigned = unassigned.length > 0;
  const openCount = unassigned.filter((task) => task.status === "todo").length;
  const nav = $("project-nav");
  clear(nav);
  if (hasUnassigned) {
    nav.append(unassignedButton(openCount, Boolean(options.unassignedActive), options.onOpenUnassigned));
  }
  if (!projects.length) {
    nav.append(el("p", { className: "muted", text: "还没有项目" }));
  }
  for (const project of projects) {
    nav.append(projectButton(project, activeId, onOpen));
  }
  if (archived.length) {
    nav.append(el("div", { className: "nav-label", text: "已归档" }));
    for (const project of archived) {
      nav.append(projectButton(project, activeId, onOpen));
    }
  }
  return { projects, hasUnassigned };
}

function unassignedButton(openCount, active, onOpen) {
  const button = el("button", {
    className: `project-link${active ? " is-active" : ""}`,
    type: "button",
    "data-unassigned": "true",
  }, [
    el("span", { text: "无项目" }),
    el("span", { className: "project-count", text: String(openCount) }),
  ]);
  button.addEventListener("click", () => {
    if (onOpen) onOpen();
  });
  return button;
}

function projectButton(project, activeId, onOpen) {
  const button = el("button", {
    className: `project-link${project.id === activeId ? " is-active" : ""}`,
    type: "button",
    "data-id": String(project.id),
  }, [
    el("span", { text: project.name }),
    el("span", { className: "project-count", text: String(project.open_count) }),
  ]);
  button.addEventListener("click", () => onOpen(project.id));
  return button;
}

export async function renderProjectPage(projectId, handlers) {
  const projects = await api.projects(true);
  const project = projects.find((item) => item.id === projectId);
  const root = $("view-project");
  clear(root);
  if (!project) {
    root.append(el("div", { className: "empty" }, [
      el("strong", { text: "项目不存在" }),
      el("p", { text: "它可能已经被删除。" }),
    ]));
    return null;
  }

  $("page-title").textContent = project.name;
  $("date-label").textContent = project.archived ? "已归档项目" : "项目详情";

  const hero = el("section", { className: "project-hero" }, [
    el("p", { text: project.summary || "还没有项目说明。" }),
    el("div", { className: "hero-actions" }, [
      el("button", { className: "btn btn-ghost", type: "button", text: "编辑项目", onClick: () => openProjectEditor(project, handlers) }),
      el("button", {
        className: "btn btn-ghost",
        type: "button",
        text: project.archived ? "取消归档" : "归档",
        onClick: async () => {
          await api.updateProject(project.id, { archived: !project.archived });
          await handlers.refresh();
        },
      }),
      el("button", {
        className: "btn btn-danger",
        type: "button",
        text: "删除项目",
        onClick: () => removeProject(project, handlers),
      }),
    ]),
  ]);
  root.append(hero);

  const tasks = await api.tasks({ project_id: project.id });
  const open = tasks.filter((task) => task.status === "todo");
  const done = tasks.filter((task) => task.status === "done");
  if (!tasks.length) {
    root.append(el("div", { className: "empty" }, [
      el("strong", { text: "这个项目还没有任务" }),
      el("p", { text: "用上方输入框添加，或打开任务后再改所属项目。" }),
    ]));
    return project;
  }
  if (open.length) root.append(taskGroup("未完成", open, handlers));
  if (done.length) root.append(taskGroup("已完成", done, handlers));
  return project;
}

export async function renderUnassignedPage(handlers) {
  const root = $("view-project");
  clear(root);
  $("page-title").textContent = "无项目";
  $("date-label").textContent = "未归入项目的任务";
  root.append(el("section", { className: "project-hero" }, [
    el("p", { text: "这里收纳没有归入项目的任务，包括往日已完成的。可以打开编辑、改回未完成或删除。" }),
  ]));

  const tasks = await api.tasks({ unassigned: true });
  const open = tasks.filter((task) => task.status === "todo");
  const done = tasks.filter((task) => task.status === "done");
  if (!tasks.length) {
    root.append(el("div", { className: "empty" }, [
      el("strong", { text: "还没有无项目的任务" }),
      el("p", { text: "用上方输入框添加，或打开任务后把所属项目改成无项目。" }),
    ]));
    return;
  }
  if (open.length) root.append(taskGroup("未完成", open, handlers));
  if (done.length) root.append(taskGroup("已完成", done, handlers));
}

function taskGroup(title, items, handlers) {
  const section = el("section", { className: "group" });
  section.append(el("div", { className: "group-head" }, [
    el("h2", { text: title }),
    el("span", { className: "count", text: `${items.length} 件` }),
  ]));
  const list = el("div", { className: "task-list" });
  const today = new Date();
  const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  for (const task of items) list.append(renderTask(task, iso, handlers));
  section.append(list);
  return section;
}

function desktopMethod(name) {
  const method = window.pywebview && window.pywebview.api && window.pywebview.api[name];
  return typeof method === "function" ? method : null;
}

export async function resolveDesktopMethod(name) {
  const ready = desktopMethod(name);
  if (ready) return ready;
  if (!window.pywebview) return null;
  await new Promise((resolve) => {
    if (desktopMethod(name)) {
      resolve();
      return;
    }
    const timer = window.setTimeout(resolve, 3000);
    window.addEventListener("pywebviewready", () => {
      window.clearTimeout(timer);
      resolve();
    }, { once: true });
  });
  return desktopMethod(name);
}

export async function pickGitRepoFolder(pathInput) {
  const chooser = await resolveDesktopMethod("choose_git_repo_directory");
  if (!chooser) {
    showToast("未能打开文件夹选择框，请手动粘贴路径");
    return;
  }
  try {
    const result = await chooser();
    if (result && result.cancelled) return;
    if (!result || !result.ok || !result.path) {
      showToast("选择文件夹失败");
      return;
    }
    pathInput.value = result.path;
  } catch (_error) {
    showToast("选择文件夹失败");
  }
}

export function gitRepoFields(project) {
  const pathInput = el("input", {
    type: "text",
    maxlength: "1000",
    placeholder: "粘贴或选择存放工作文件的文件夹路径",
    autocomplete: "off",
  });
  pathInput.value = project && project.git_repo_path ? project.git_repo_path : "";
  const row = el("div", { className: "git-bind-row" }, [
    pathInput,
    el("button", {
      className: "btn btn-ghost",
      type: "button",
      text: "选择文件夹",
      onClick: () => pickGitRepoFolder(pathInput),
    }),
  ]);
  return { pathInput, node: field("关联本地文件夹（可选）", row) };
}

// save(path) 负责把路径写到后端；传空字符串表示解除关联
export function openFolderBinder(currentPath, save, onSaved) {
  const pathInput = el("input", {
    type: "text",
    maxlength: "1000",
    placeholder: "粘贴或选择存放工作文件的文件夹路径",
    autocomplete: "off",
  });
  pathInput.value = currentPath || "";
  openDrawer(currentPath ? "已关联文件夹" : "关联文件夹", [
    el("p", {
      className: "muted",
      text: "选一个放工作文件的文件夹，比如存放文档、表格的目录。周报会列出所选日期里新建或修改过的文件，只保存本机路径，不会复制文件。如果它是 Git 仓库，则改为读取提交记录。桌面窗口可直接选择文件夹；未能打开选择框时请手动粘贴路径。",
    }),
    el("div", { className: "git-bind-row" }, [
      pathInput,
      el("button", {
        className: "btn btn-ghost",
        type: "button",
        text: "选择文件夹",
        onClick: () => pickGitRepoFolder(pathInput),
      }),
    ]),
  ], [
    el("button", { className: "btn btn-ghost", type: "button", text: "取消", onClick: closeDrawer }),
    el("button", {
      className: "btn btn-ghost",
      type: "button",
      text: "解除关联",
      onClick: async () => {
        try {
          await save("");
          closeDrawer();
          if (onSaved) await onSaved();
          showToast("已解除文件夹关联");
        } catch (error) {
          showToast(error.message || "解除失败");
        }
      },
    }),
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "保存",
      onClick: async () => {
        try {
          await save(pathInput.value.trim());
          closeDrawer();
          if (onSaved) await onSaved();
          showToast(pathInput.value.trim() ? "已关联文件夹" : "已解除文件夹关联");
        } catch (error) {
          showToast(error.message || "保存失败");
        }
      },
    }),
  ]);
  pathInput.focus();
}

export function openProjectEditor(project, handlers) {
  const name = el("input", { type: "text", maxlength: "80", value: project ? project.name : "" });
  const summary = el("textarea", { maxlength: "2000" });
  summary.value = project ? project.summary : "";
  const gitFields = gitRepoFields(project);
  openDrawer(project ? "编辑项目" : "新建项目", [
    field("项目名称", name),
    field("项目内容", summary),
    gitFields.node,
  ], [
    el("button", { className: "btn btn-ghost", type: "button", text: "取消", onClick: closeDrawer }),
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "保存",
      onClick: async () => {
        const payload = {
          name: name.value.trim(),
          summary: summary.value.trim(),
          git_repo_path: gitFields.pathInput.value.trim(),
        };
        if (!payload.name) {
          showToast("请填写项目名称");
          return;
        }
        try {
          if (project) await api.updateProject(project.id, payload);
          else {
            const created = await api.createProject(payload);
            closeDrawer();
            handlers.openProject(created.id);
            return;
          }
          closeDrawer();
          await handlers.refresh();
        } catch (error) {
          showToast(error.message || "保存失败");
        }
      },
    }),
  ]);
  name.focus();
}

async function removeProject(project, handlers) {
  const tasks = await api.tasks({ project_id: project.id });
  await api.deleteProject(project.id);
  handlers.openToday();
  await handlers.refresh();
  showToast("已删除项目，任务仍保留", "撤销", async () => {
    const restored = await api.createProject({
      name: project.name,
      summary: project.summary,
      git_repo_path: project.git_repo_path || "",
    });
    if (project.archived) await api.updateProject(restored.id, { archived: true });
    for (const task of tasks) {
      await api.updateTask(task.id, { project_id: restored.id });
    }
    handlers.openProject(restored.id);
    await handlers.refresh();
  });
}

export const FILE_SOURCE_LABELS = { created: "新建", modified: "修改", manual: "手动关联" };

async function pickTaskFiles() {
  const chooser = await resolveDesktopMethod("choose_task_files");
  if (!chooser) return null;
  try {
    const result = await chooser();
    if (result && result.cancelled) return [];
    if (!result || !result.ok) {
      showToast("选择文件失败");
      return [];
    }
    return result.paths || [];
  } catch (_error) {
    showToast("选择文件失败");
    return [];
  }
}

function taskFilesSection(task) {
  const list = el("div", { className: "task-file-list" });
  const pathInput = el("input", {
    type: "text",
    maxlength: "1000",
    placeholder: "粘贴文件路径，或点“选择文件”",
    autocomplete: "off",
  });
  const refresh = async () => {
    clear(list);
    let files = [];
    try {
      files = await api.taskFiles(task.id);
    } catch (error) {
      showToast(error.message || "读取关联文件失败");
    }
    if (!files.length) {
      list.append(el("p", { className: "muted", text: "还没有关联文件。交给 Agent 执行时，新建或修改的文件会自动记在这里。" }));
    }
    for (const item of files) {
      const meta = `${FILE_SOURCE_LABELS[item.source] || ""}${item.exists ? "" : " · 文件已不存在"}`;
      list.append(el("div", { className: "task-file-item" }, [
        el("div", { className: "task-file-name" }, [
          el("strong", { text: item.name }),
          el("span", { className: "muted", text: meta }),
        ]),
        el("button", {
          className: "btn btn-ghost",
          type: "button",
          text: "移除",
          title: "只移除记录，不会删除电脑上的文件",
          onClick: async () => {
            try {
              await api.removeTaskFile(task.id, item.id);
              await refresh();
            } catch (error) {
              showToast(error.message || "移除失败");
            }
          },
        }),
      ]));
    }
  };
  const addPath = async (path) => {
    try {
      await api.addTaskFile(task.id, path);
      return true;
    } catch (error) {
      showToast(error.message || "添加失败");
      return false;
    }
  };
  const pickButton = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "选择文件",
    onClick: async () => {
      const paths = await pickTaskFiles();
      if (paths === null) {
        showToast("未能打开文件选择框，请手动粘贴路径");
        return;
      }
      for (const path of paths) await addPath(path);
      await refresh();
    },
  });
  const addButton = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "添加",
    onClick: async () => {
      const path = pathInput.value.trim();
      if (!path) return;
      if (await addPath(path)) pathInput.value = "";
      await refresh();
    },
  });
  refresh();
  return el("div", { className: "field task-files" }, [
    el("label", { text: "关联文件（添加和移除立即生效）" }),
    list,
    el("div", { className: "git-bind-row" }, [pathInput, pickButton, addButton]),
  ]);
}

export async function openTaskEditor(task, handlers) {
  const projects = await api.projects(true);
  const title = el("input", { type: "text", maxlength: "200" });
  title.value = task ? task.title : "";
  const detail = el("textarea", { maxlength: "4000" });
  detail.value = task ? task.detail : "";
  const projectSelect = el("select");
  projectSelect.append(el("option", { value: "", text: "无项目" }));
  for (const project of projects) {
    const option = el("option", { value: String(project.id), text: project.archived ? `${project.name}（已归档）` : project.name });
    projectSelect.append(option);
  }
  projectSelect.value = task && task.project_id ? String(task.project_id) : (handlers.defaultProjectId ? String(handlers.defaultProjectId) : "");
  const priority = el("select");
  for (const [value, label] of [["high", "高优先级"], ["medium", "中优先级"], ["low", "低优先级"]]) {
    priority.append(el("option", { value, text: label }));
  }
  priority.value = task ? task.priority : "medium";
  const due = el("input", { type: "date" });
  if (task && task.due_date) due.value = task.due_date;
  else if (!task) due.value = $("quick-due") ? $("quick-due").value : "";
  const dueTime = el("input", { type: "time" });
  if (task && task.due_time) dueTime.value = task.due_time;
  else if (!task && $("quick-due-time")) dueTime.value = $("quick-due-time").value;
  const syncDueTime = () => {
    dueTime.disabled = !due.value;
    if (!due.value) dueTime.value = "";
  };
  due.addEventListener("change", syncDueTime);
  syncDueTime();

  const actions = [
    el("button", { className: "btn btn-ghost", type: "button", text: "取消", onClick: closeDrawer }),
  ];
  if (task) {
    actions.unshift(el("button", {
      className: "btn btn-danger",
      type: "button",
      text: "删除",
      onClick: async () => {
        closeDrawer();
        await handlers.onDelete(task);
      },
    }));
  }
  actions.push(el("button", {
    className: "btn btn-primary",
    type: "button",
    text: "保存",
    onClick: async () => {
      const payload = {
        title: title.value.trim(),
        detail: detail.value.trim(),
        priority: priority.value,
      };
      if (!payload.title) {
        showToast("请填写任务标题");
        return;
      }
      if (projectSelect.value) payload.project_id = Number(projectSelect.value);
      else if (task) payload.clear_project = true;
      if (due.value) {
        payload.due_date = due.value;
        if (dueTime.value) payload.due_time = dueTime.value;
        else if (task) payload.clear_due_time = true;
      } else if (task) {
        payload.clear_due_date = true;
      }
      try {
        if (task) await api.updateTask(task.id, payload);
        else await api.createTask(payload);
        closeDrawer();
        await handlers.refresh();
      } catch (error) {
        showToast(error.message || "保存失败");
      }
    },
  }));

  const body = [
    field("标题", title),
    field("备注", detail),
    field("所属项目", projectSelect),
    field("优先级", priority),
    field("截止日期", due),
    field("截止时间", dueTime),
  ];
  if (task) {
    body.push(taskFilesSection(task));
    const dates = el("div", { className: "task-dates" }, [
      el("p", { text: `创建日 ${formatStampDate(task.created_at)}` }),
    ]);
    if (task.status === "done" && task.completed_at) {
      dates.append(el("p", { text: `完成日 ${formatStampDate(task.completed_at)}` }));
    }
    body.push(dates);
  }
  openDrawer(task ? "编辑任务" : "新建任务", body, actions);
  title.focus();
}
