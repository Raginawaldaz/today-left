import { api } from "./api.js";
import { $, clear, el, formatDateLabel, formatDue, priorityLabel, showToast } from "./ui.js";

const GROUPS = [
  { key: "overdue", title: "已逾期" },
  { key: "due_today", title: "今天到期" },
  { key: "in_progress", title: "进行中" },
  { key: "later", title: "以后", collapsed: true },
  { key: "done_today", title: "今天已完成" },
];

export function renderToday(board, handlers) {
  $("date-label").textContent = formatDateLabel(board.today);
  const title = $("page-title");
  clear(title);
  const count = el("span", { text: String(board.remaining) });
  count.id = "remaining-count";
  title.append(document.createTextNode("还差 "), count, document.createTextNode(" 件"));

  const totalToday = board.remaining + board.done_today_count;
  const ratio = totalToday === 0 ? 0 : Math.round((board.done_today_count / totalToday) * 100);
  $("progress-fill").style.width = `${ratio}%`;
  $("progress-ratio").textContent = `${board.done_today_count} / ${totalToday}`;
  $("progress-label").textContent = board.remaining === 0 && board.done_today_count > 0
    ? "今天的事项都做完了"
    : board.remaining === 0
      ? "今天还没有待办"
      : "当天完成进度";

  const root = $("view-today");
  clear(root);

  const hasAny = GROUPS.some((group) => board[group.key].length > 0);
  if (!hasAny) {
    root.append(el("div", { className: "empty" }, [
      el("strong", { text: "今天还是空的" }),
      el("p", { text: "在上方写下第一件事。没做完的内容明天还会留在这里。" }),
    ]));
    return;
  }

  for (const group of GROUPS) {
    const items = board[group.key];
    if (!items.length) continue;
    const section = el("section", { className: "group" });
    const head = el("div", { className: "group-head" }, [
      el("h2", { text: group.title }),
      el("span", { className: "count", text: `${items.length} 件` }),
    ]);
    const list = el("div", { className: "task-list" });
    if (group.collapsed) {
      list.classList.add("hidden");
      const toggle = el("button", { className: "group-toggle", type: "button", text: "展开" });
      toggle.addEventListener("click", () => {
        const hidden = list.classList.toggle("hidden");
        toggle.textContent = hidden ? "展开" : "收起";
      });
      head.append(toggle);
    }
    for (const task of items) list.append(renderTask(task, board.today, handlers));
    section.append(head, list);
    root.append(section);
  }
}

export function renderTask(task, today, handlers) {
  const done = task.status === "done";
  const check = el("button", {
    className: `check${done ? " is-on" : ""}`,
    type: "button",
    "aria-label": done ? "标为未完成" : "标为完成",
  });
  if (done) check.textContent = "✓";
  check.addEventListener("click", (event) => {
    event.stopPropagation();
    handlers.onToggle(task);
  });

  const meta = el("div", { className: "task-meta" });
  meta.append(el("span", { className: `pill ${task.priority}`, text: priorityLabel(task.priority) }));
  if (task.project_name) meta.append(el("span", { text: task.project_name }));
  if (task.due_date) {
    const overdue = !done && task.due_date < today;
    meta.append(el("span", {
      className: `due${overdue ? " is-overdue" : ""}`,
      text: overdue
        ? `已逾期 · ${formatDue(task.due_date, today, task.due_time)}`
        : formatDue(task.due_date, today, task.due_time),
    }));
  }

  const main = el("div", { className: "task-main" }, [
    el("div", { className: "task-title", text: task.title }),
    meta,
  ]);
  main.addEventListener("click", () => handlers.onOpen(task));

  const actions = el("div", { className: "task-actions" }, [
    el("button", { type: "button", text: "删除", onClick: (event) => {
      event.stopPropagation();
      handlers.onDelete(task);
    } }),
  ]);

  return el("article", { className: `task${done ? " is-done" : ""}` }, [check, main, actions]);
}

export async function loadToday(handlers) {
  const board = await api.today();
  renderToday(board, handlers);
  return board;
}

export async function quickAdd(title, dueDate, dueTime) {
  const payload = { title, priority: "medium" };
  if (dueDate) payload.due_date = dueDate;
  if (dueDate && dueTime) payload.due_time = dueTime;
  await api.createTask(payload);
}

export async function toggleTask(task) {
  await api.updateTask(task.id, { status: task.status === "done" ? "todo" : "done" });
}

export async function removeTask(task, refresh) {
  const deleted = await api.deleteTask(task.id);
  await refresh();
  showToast("已删除任务", "撤销", async () => {
    await api.restoreTask(deleted);
    await refresh();
  });
}
