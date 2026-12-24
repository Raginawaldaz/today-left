import { api } from "./api.js";
import { $, clear, el, formatStampDate, showToast } from "./ui.js";
import { renderTask } from "./today.js";
import { closeDrawer, field, openDrawer } from "./drawer.js";

export async function renderProjectNav(activeId, onOpen) {
  const projects = await api.projects();
  const archived = (await api.projects(true)).filter((item) => item.archived);
  const nav = $("project-nav");
  clear(nav);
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
  return projects;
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

export function openProjectEditor(project, handlers) {
  const name = el("input", { type: "text", maxlength: "80", value: project ? project.name : "" });
  const summary = el("textarea", { maxlength: "2000" });
  summary.value = project ? project.summary : "";
  openDrawer(project ? "编辑项目" : "新建项目", [
    field("项目名称", name),
    field("项目内容", summary),
  ], [
    el("button", { className: "btn btn-ghost", type: "button", text: "取消", onClick: closeDrawer }),
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "保存",
      onClick: async () => {
        const payload = { name: name.value.trim(), summary: summary.value.trim() };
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
    const restored = await api.createProject({ name: project.name, summary: project.summary });
    if (project.archived) await api.updateProject(restored.id, { archived: true });
    for (const task of tasks) {
      await api.updateTask(task.id, { project_id: restored.id });
    }
    handlers.openProject(restored.id);
    await handlers.refresh();
  });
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
      if (due.value) payload.due_date = due.value;
      else if (task) payload.clear_due_date = true;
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
  ];
  if (task) {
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
