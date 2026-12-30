import { api } from "./api.js";
import { $, el, showToast } from "./ui.js";
import { closeDrawer, drawerOpen, drawerTitle, openDrawer } from "./drawer.js";

const SMART_TITLE = "智能录入";
const IMAGE_MIMES = new Set(["image/png", "image/jpeg", "image/jpg", "image/webp"]);
const IMAGE_SUFFIXES = new Set([".png", ".jpg", ".jpeg", ".webp"]);
const DOCUMENT_SUFFIXES = new Set([".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv", ".pdf"]);
const DOCUMENT_ACCEPT = ".docx,.xlsx,.pptx,.txt,.md,.csv,.pdf";
const FULL_ACCEPT = `.png,.jpg,.jpeg,.webp,${DOCUMENT_ACCEPT}`;
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_DOCUMENT_BYTES = 20 * 1024 * 1024;
const MAX_IMAGES = 4;
const MAX_DOCUMENTS = 4;

let abortController = null;
let activeSmart = null;

window.addEventListener("today-left:drawer-closed", () => {
  activeSmart = null;
});

function base64ToFile(image) {
  const binary = atob(image.data || "");
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return new File([bytes], image.name || "shot.png", { type: image.mime || "image/png" });
}

function fillSmart(target, incoming) {
  const text = String((incoming && incoming.text) || "").trim();
  if (text) {
    target.text.value = target.text.value.trim() ? `${target.text.value}\n${text}` : text;
  }
  const images = (incoming && incoming.images) || [];
  if (images.length) target.addFiles(images.map(base64ToFile));
  for (const note of (incoming && incoming.notes) || []) showToast(note);
  target.text.focus();
}

function fileSuffix(file) {
  const name = (file.name || "").toLowerCase();
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot) : "";
}

function fileKind(file) {
  const suffix = fileSuffix(file);
  if (IMAGE_SUFFIXES.has(suffix) && IMAGE_MIMES.has((file.type || "").toLowerCase())) return "image";
  if (DOCUMENT_SUFFIXES.has(suffix)) return "document";
  return "";
}

function formatFileSize(size) {
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.ceil(size / 1024))} KB`;
}

export function receiveSmartDrop(incoming) {
  if (drawerOpen()) {
    if (activeSmart && drawerTitle() === SMART_TITLE) {
      fillSmart(activeSmart, incoming);
      return Promise.resolve();
    }
    showToast("请先关闭当前面板");
    return Promise.resolve();
  }
  return openSmartDrawer(null, incoming);
}

export async function openSmartDrawer(handlers, incoming = null) {
  const openHandlers = handlers || window.__todayLeftHandlers;
  const status = await api.settings();
  const canExtract = Boolean(status.ai_ready);
  const viaAgent = status.ai_source === "agent";
  const notReady = status.ai_note || "还没有配置 LLM，请先到设置页填写接口信息";
  if (!canExtract && !incoming) {
    openDrawer("智能录入", [
      el("p", { className: "muted", text: `${notReady}。你可以继续手动添加任务。` }),
    ], [
      el("button", { className: "btn btn-ghost", type: "button", text: "关闭", onClick: closeDrawer }),
      el("button", {
        className: "btn btn-primary",
        type: "button",
        text: "去设置",
        onClick: () => {
          closeDrawer();
          if (openHandlers) openHandlers.openSettings();
        },
      }),
    ]);
    return;
  }

  const text = el("textarea", {
    maxlength: "20000",
    placeholder: status.ai_supports_vision
      ? "粘贴文字，或添加截图和文档。确认前可以再改。"
      : "粘贴需求、聊天记录或随手记下的事项，也可以添加文档。确认前可以再改。",
  });
  text.rows = 8;
  const statusLine = el("p", {
    className: "muted",
    text: canExtract
      ? `${viaAgent ? `由 ${status.ai_label} 整理，` : ""}识别结果会先变成草稿，不会立刻写入清单。`
      : `${notReady}。拖入的内容已填入，配置后才能整理。`,
  });
  const draftBox = el("div", { className: "draft-box" });
  const attachments = [];
  const preview = el("div", { className: "file-preview" });
  const fileInput = el("input", {
    type: "file",
    accept: status.ai_supports_vision ? FULL_ACCEPT : DOCUMENT_ACCEPT,
    multiple: "true",
  });
  fileInput.classList.add("hidden");
  const drop = el("div", { className: "dropzone" });
  drop.append(
    el("p", {
      text: status.ai_supports_vision
        ? "把图片或文档拖到这里，也可以 Ctrl+V 粘贴截图。"
        : "把文档拖到这里，也可以直接输入文字。",
    }),
    el("p", {
      className: "muted",
      text: "支持 PNG、JPG、WebP，以及 DOCX、XLSX、PPTX、TXT、MD、CSV、PDF。图片最多 4 张（单张 10MB），文档最多 4 个（单个 20MB）；PDF 仅支持文本型。",
    }),
  );
  if (!status.ai_supports_vision) {
    drop.append(el("p", {
      className: "muted",
      text: viaAgent
        ? `${status.ai_label} 当前不支持图片；仍可上传文档。`
        : "当前模型不支持图片；仍可上传文档。如需识别图片，请在设置里勾选支持图片输入。",
    }));
  }
  drop.append(
    el("button", { className: "btn btn-ghost", type: "button", text: "选择文件", onClick: () => fileInput.click() }),
    fileInput,
    preview,
  );

  const submit = el("button", { className: "btn btn-primary", type: "button", text: "开始整理" });
  const cancel = el("button", { className: "btn btn-ghost hidden", type: "button", text: "取消识别" });

  function redrawAttachments() {
    preview.replaceChildren();
    attachments.forEach((attachment, index) => {
      const remove = el("button", { className: "btn btn-ghost", type: "button", text: "移除" });
      remove.addEventListener("click", () => {
        if (attachment.url) URL.revokeObjectURL(attachment.url);
        attachments.splice(index, 1);
        redrawAttachments();
      });
      if (attachment.kind === "image") {
        const img = el("img", { alt: attachment.file.name || "图片" });
        img.src = attachment.url;
        preview.append(el("div", { className: "shot-card" }, [img, remove]));
      } else {
        const name = attachment.file.name || "文档";
        preview.append(el("div", { className: "file-card" }, [
          el("div", { className: "file-badge", text: fileSuffix(attachment.file).slice(1).toUpperCase() }),
          el("div", { className: "file-name", text: name, title: name }),
          el("div", { className: "file-size muted", text: formatFileSize(attachment.file.size) }),
          remove,
        ]));
      }
    });
  }

  function addFiles(fileList) {
    for (const file of Array.from(fileList || [])) {
      const kind = fileKind(file);
      if (!kind) {
        showToast(`${file.name || "该文件"}：不支持的文件格式`);
        continue;
      }
      const imageCount = attachments.filter((item) => item.kind === "image").length;
      const documentCount = attachments.filter((item) => item.kind === "document").length;
      if (kind === "image") {
        if (!status.ai_supports_vision) {
          showToast("当前模型不支持图片，可上传文档或输入文字");
          continue;
        }
        if (file.size > MAX_IMAGE_BYTES) {
          showToast("单张图片不能超过 10MB");
          continue;
        }
        if (imageCount >= MAX_IMAGES) {
          showToast("一次最多 4 张图片");
          continue;
        }
      } else {
        if (file.size > MAX_DOCUMENT_BYTES) {
          showToast("单个文档不能超过 20MB");
          continue;
        }
        if (documentCount >= MAX_DOCUMENTS) {
          showToast("一次最多 4 个文档");
          continue;
        }
      }
      attachments.push({
        file,
        kind,
        url: kind === "image" ? URL.createObjectURL(file) : null,
      });
    }
    redrawAttachments();
  }

  submit.addEventListener("click", () => runExtract());
  cancel.addEventListener("click", () => {
    if (abortController) abortController.abort();
    if (viaAgent) api.aiCancel().catch(() => {});
  });
  text.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      runExtract();
    }
  });
  fileInput.addEventListener("change", () => {
    addFiles(fileInput.files || []);
    fileInput.value = "";
  });
  drop.addEventListener("dragover", (event) => {
    event.preventDefault();
    drop.classList.add("is-over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("is-over"));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    drop.classList.remove("is-over");
    addFiles(event.dataTransfer ? event.dataTransfer.files : []);
  });

  const onPaste = (event) => {
    if ($("drawer").classList.contains("hidden")) return;
    const items = event.clipboardData ? [...event.clipboardData.items] : [];
    const files = items.filter((item) => item.type.startsWith("image/")).map((item) => item.getAsFile()).filter(Boolean);
    if (!files.length) return;
    event.preventDefault();
    addFiles(files);
  };
  if (window.__todayLeftPaste) document.removeEventListener("paste", window.__todayLeftPaste);
  window.__todayLeftPaste = onPaste;
  document.addEventListener("paste", onPaste);

  async function runExtract() {
    if (!canExtract) {
      showToast(notReady);
      return;
    }
    if (!text.value.trim() && !attachments.length) {
      showToast("请先输入文字、图片或文档");
      return;
    }
    abortController = new AbortController();
    submit.disabled = true;
    cancel.classList.remove("hidden");
    const startedAt = Date.now();
    const waitText = viaAgent ? `正在让 ${status.ai_label} 整理` : "正在整理";
    const tick = () => {
      const seconds = Math.floor((Date.now() - startedAt) / 1000);
      statusLine.textContent = `${waitText}，已等待 ${seconds} 秒，可以随时取消…`;
    };
    tick();
    const timer = window.setInterval(tick, 1000);
    draftBox.replaceChildren();
    try {
      let draft;
      if (attachments.length) {
        const form = new FormData();
        form.append("text", text.value);
        for (const attachment of attachments) {
          const field = attachment.kind === "image" ? "images" : "documents";
          form.append(field, attachment.file, attachment.file.name || "file");
        }
        draft = await api.extractForm(form, abortController.signal);
      } else {
        draft = await api.extract({ text: text.value }, abortController.signal);
      }
      statusLine.textContent = "请检查草稿，确认后再保存。";
      renderDraft(draftBox, draft, openHandlers);
    } catch (error) {
      if (error.name === "AbortError") statusLine.textContent = "已取消。原文和文件还在，可以再试。";
      else statusLine.textContent = error.message || "识别失败，原文和文件还在。";
    } finally {
      window.clearInterval(timer);
      submit.disabled = false;
      cancel.classList.add("hidden");
      abortController = null;
    }
  }

  if (!canExtract) submit.disabled = true;
  const settingsButton = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "去设置",
    onClick: () => {
      closeDrawer();
      if (openHandlers) openHandlers.openSettings();
    },
  });
  openDrawer(SMART_TITLE, [
    el("div", { className: "field" }, [el("label", { text: "输入内容" }), text]),
    drop,
    statusLine,
    draftBox,
  ], canExtract ? [cancel, submit] : [settingsButton, submit]);
  activeSmart = { text, addFiles };
  if (incoming) fillSmart(activeSmart, incoming);
  else text.focus();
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
