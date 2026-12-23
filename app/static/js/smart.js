import { api } from "./api.js";
import { $, el, showToast } from "./ui.js";
import { closeDrawer, openDrawer } from "./drawer.js";

let abortController = null;

export async function openSmartDrawer(handlers) {
  const status = await api.settings();
  if (!status.llm_configured) {
    openDrawer("智能录入", [
      el("p", { className: "muted", text: "还没有配置 LLM。你可以继续手动添加任务，或先到设置页填写接口信息。" }),
    ], [
      el("button", { className: "btn btn-ghost", type: "button", text: "关闭", onClick: closeDrawer }),
      el("button", {
        className: "btn btn-primary",
        type: "button",
        text: "去设置",
        onClick: () => {
          closeDrawer();
          handlers.openSettings();
        },
      }),
    ]);
    return;
  }

  const text = el("textarea", {
    maxlength: "20000",
    placeholder: "粘贴需求、聊天记录或随手记下的事项。确认前可以再改。",
  });
  text.rows = 8;
  const statusLine = el("p", { className: "muted", text: "识别结果会先变成草稿，不会立刻写入清单。" });
  const draftBox = el("div", { className: "draft-box" });

  const submit = el("button", { className: "btn btn-primary", type: "button", text: "开始整理" });
  const cancel = el("button", { className: "btn btn-ghost hidden", type: "button", text: "取消识别" });

  submit.addEventListener("click", () => runExtract());
  cancel.addEventListener("click", () => {
    if (abortController) abortController.abort();
  });
  text.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      runExtract();
    }
  });

  async function runExtract() {
    if (!text.value.trim()) {
      showToast("请先输入要整理的内容");
      return;
    }
    abortController = new AbortController();
    submit.disabled = true;
    cancel.classList.remove("hidden");
    statusLine.textContent = "正在整理，请稍候…";
    draftBox.replaceChildren();
    try {
      const draft = await api.extract({ text: text.value }, abortController.signal);
      statusLine.textContent = "请检查草稿，确认后再保存。";
      renderDraft(draftBox, draft, handlers);
    } catch (error) {
      if (error.name === "AbortError") statusLine.textContent = "已取消。原文还在，可以再试。";
      else statusLine.textContent = error.message || "识别失败，原文还在。";
    } finally {
      submit.disabled = false;
      cancel.classList.add("hidden");
      abortController = null;
    }
  }

  openDrawer("智能录入", [
    el("div", { className: "field" }, [el("label", { text: "输入内容" }), text]),
    statusLine,
    draftBox,
  ], [cancel, submit]);
  text.focus();
}

async function renderDraft(box, draft, handlers) {
  const projects = await api.projects(true);
  box.replaceChildren();
  const cards = [];

  draft.projects.forEach((project, index) => {
    const card = el("section", { className: "draft-card" });
    const name = el("input", { type: "text", maxlength: "80" });
    name.value = project.name;
    const summary = el("textarea", { maxlength: "2000" });
    summary.value = project.summary || "";
    const merge = el("select");
    merge.append(el("option", { value: "", text: "保存为新项目或同名项目" }));
    for (const item of projects) {
      merge.append(el("option", { value: String(item.id), text: `并入：${item.name}` }));
    }
    if (project.existing_id) merge.value = String(project.existing_id);

    const taskList = el("div", { className: "draft-tasks" });
    const taskState = project.tasks.map((task) => ({ ...task }));

    function redrawTasks() {
      taskList.replaceChildren();
      taskState.forEach((task, taskIndex) => {
        const title = el("input", { type: "text", maxlength: "200" });
        title.value = task.title;
        title.addEventListener("input", () => {
          task.title = title.value;
        });
        const due = el("input", { type: "date" });
        due.value = task.due_date || "";
        due.addEventListener("change", () => {
          task.due_date = due.value || null;
        });
        const priority = el("select");
        for (const [value, label] of [["high", "高"], ["medium", "中"], ["low", "低"]]) {
          priority.append(el("option", { value, text: label }));
        }
        priority.value = task.priority || "medium";
        priority.addEventListener("change", () => {
          task.priority = priority.value;
        });
        const remove = el("button", {
          className: "btn btn-ghost",
          type: "button",
          text: "删除",
          onClick: () => {
            taskState.splice(taskIndex, 1);
            redrawTasks();
          },
        });
        taskList.append(el("div", { className: "draft-task" }, [title, priority, due, remove]));
      });
    }
    redrawTasks();

    card.append(
      el("div", { className: "field" }, [el("label", { text: "项目名称" }), name]),
      el("div", { className: "field" }, [el("label", { text: "项目内容" }), summary]),
      el("div", { className: "field" }, [el("label", { text: "保存到" }), merge]),
      taskList,
      el("button", {
        className: "btn btn-ghost",
        type: "button",
        text: "添加一条待办",
        onClick: () => {
          taskState.push({ title: "", detail: "", priority: "medium", due_date: null });
          redrawTasks();
        },
      }),
    );
    cards.push({ name, summary, merge, taskState, index });
    box.append(card);
  });

  box.append(el("div", { className: "drawer-actions" }, [
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "确认保存",
      onClick: async () => {
        const projectsPayload = [];
        for (const card of cards) {
          const tasks = card.taskState
            .map((task) => ({
              title: task.title.trim(),
              detail: task.detail || "",
              priority: task.priority || "medium",
              due_date: task.due_date || null,
            }))
            .filter((task) => task.title);
          if (!card.name.value.trim() || !tasks.length) continue;
          projectsPayload.push({
            name: card.name.value.trim(),
            summary: card.summary.value.trim(),
            existing_id: card.merge.value ? Number(card.merge.value) : null,
            tasks,
          });
        }
        if (!projectsPayload.length) {
          showToast("请至少保留一条待办");
          return;
        }
        try {
          await api.importDraft({ projects: projectsPayload });
          closeDrawer();
          await handlers.refresh();
          showToast("已保存到清单");
        } catch (error) {
          showToast(error.message || "保存失败");
        }
      },
    }),
  ]));
}
