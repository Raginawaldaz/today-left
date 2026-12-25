import { api } from "./api.js";
import { FILE_SOURCE_LABELS, openFolderBinder } from "./projects.js";
import { $, clear, el, localTodayIso, priorityLabel, showToast } from "./ui.js";

const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
const PROMPT_PLACEHOLDER = "在这里填写你的周报分类、格式或语气要求，留空则按默认方式简洁总结";

const weeklyState = {
  preset: "this-week",
  rangeStart: "",
  rangeEnd: "",
  selectedDates: [],
  dateCounts: [],
  tasks: [],
  selectedIds: new Set(),
  gitProjects: [],
  selectedCommits: new Set(),
  selectedFiles: new Set(),
  readFiles: new Set(),
  readTaskFiles: new Set(),
  onlyMyCommits: true,
  includeIncomplete: false,
  prompt: "",
  savedPrompt: "",
  output: "",
  aiReady: false,
  aiNote: "",
  aiLabel: "",
  aiViaAgent: false,
  busy: false,
  busyStart: 0,
  collapsedGroups: new Set(),
};

let weeklyBusyTimer = null;

function busyText() {
  const seconds = Math.floor((Date.now() - weeklyState.busyStart) / 1000);
  return `正在让 ${weeklyState.aiLabel} 整理，已等待 ${seconds} 秒，可以随时取消…`;
}

function startBusy() {
  weeklyState.busy = true;
  weeklyState.busyStart = Date.now();
  window.clearInterval(weeklyBusyTimer);
  weeklyBusyTimer = window.setInterval(() => {
    const line = document.querySelector(".weekly-ai-status");
    if (line) line.textContent = busyText();
  }, 1000);
}

function stopBusy() {
  weeklyState.busy = false;
  window.clearInterval(weeklyBusyTimer);
  weeklyBusyTimer = null;
}

let weeklyAbort = null;
let weeklyGeneration = 0;
let weeklyLoadAbort = null;

function generateRequestStale(token, controller) {
  return controller.signal.aborted || token !== weeklyGeneration;
}

function parseIso(iso) {
  return new Date(`${iso}T00:00:00`);
}

function formatIso(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function addDays(iso, days) {
  const date = parseIso(iso);
  date.setDate(date.getDate() + days);
  return formatIso(date);
}

function startOfWeek(iso) {
  const date = parseIso(iso);
  const day = date.getDay();
  const diff = day === 0 ? 6 : day - 1;
  date.setDate(date.getDate() - diff);
  return formatIso(date);
}

function thisWeekRange() {
  const start = startOfWeek(localTodayIso());
  return { start, end: addDays(start, 6) };
}

function lastWeekRange() {
  const start = addDays(startOfWeek(localTodayIso()), -7);
  return { start, end: addDays(start, 6) };
}

function lastSevenRange() {
  const end = localTodayIso();
  return { start: addDays(end, -6), end };
}

function datesInRange(start, end) {
  if (!start || !end || start > end) return [];
  const items = [];
  let current = start;
  while (current <= end) {
    items.push(current);
    current = addDays(current, 1);
  }
  return items;
}

function capsuleLabel(iso, count, gitCount, fileCount) {
  const date = parseIso(iso);
  const gitText = gitCount ? ` · 提交 ${gitCount}` : "";
  const fileText = fileCount ? ` · 文件 ${fileCount}` : "";
  return `${date.getMonth() + 1}/${date.getDate()} 周${WEEKDAYS[date.getDay()].slice(1)} · ${count}${gitText}${fileText}`;
}

function exportFileName() {
  const start = weeklyState.rangeStart || localTodayIso();
  const end = weeklyState.rangeEnd || start;
  return `weekly-report-${start}_${end}.txt`;
}

function commitKey(projectId, hash) {
  return `${projectId}:${hash}`;
}

function fileKey(projectId, rel) {
  return `${projectId}:${rel}`;
}

// “无项目”在任务里是 null，在关联文件夹接口里是 0，这里统一成同一个分组
function groupedItems() {
  const groups = [];
  const index = new Map();
  const ensure = (projectId, name) => {
    const pid = projectId || null;
    const key = pid == null ? "none" : `id:${pid}`;
    if (!index.has(key)) {
      index.set(key, groups.length);
      groups.push({
        key,
        projectId: pid,
        apiId: pid == null ? 0 : pid,
        name: pid == null ? "无项目" : name,
        tasks: [],
        git: null,
      });
    }
    return groups[index.get(key)];
  };
  for (const task of weeklyState.tasks) {
    ensure(task.project_id, task.project_name || "无项目").tasks.push(task);
  }
  for (const project of weeklyState.gitProjects) {
    const group = ensure(project.project_id, project.project_name || "无项目");
    group.git = project;
    if (group.projectId != null) group.name = project.project_name || group.name;
  }
  return groups;
}

function selectedTaskIds() {
  return weeklyState.tasks.filter((task) => weeklyState.selectedIds.has(task.id)).map((task) => task.id);
}

function selectedGitCommits() {
  const grouped = [];
  for (const project of weeklyState.gitProjects) {
    const hashes = (project.commits || [])
      .filter((commit) => weeklyState.selectedCommits.has(commitKey(project.project_id, commit.hash)))
      .map((commit) => commit.hash);
    if (hashes.length) grouped.push({ project_id: project.project_id, hashes });
  }
  return grouped;
}

function allCommitKeys() {
  const keys = [];
  for (const project of weeklyState.gitProjects) {
    for (const commit of project.commits || []) {
      keys.push(commitKey(project.project_id, commit.hash));
    }
  }
  return keys;
}

function allFileKeys() {
  const keys = [];
  for (const project of weeklyState.gitProjects) {
    for (const file of project.files || []) {
      keys.push(fileKey(project.project_id, file.rel));
    }
  }
  return keys;
}

function selectedFolderFiles() {
  const grouped = [];
  for (const project of weeklyState.gitProjects) {
    const picked = (project.files || [])
      .filter((file) => weeklyState.selectedFiles.has(fileKey(project.project_id, file.rel)));
    if (!picked.length) continue;
    grouped.push({
      project_id: project.project_id,
      paths: picked.map((file) => file.rel),
      read_paths: picked
        .filter((file) => weeklyState.readFiles.has(fileKey(project.project_id, file.rel)))
        .map((file) => file.rel),
    });
  }
  return grouped;
}

function selectedTaskFileReads() {
  const wanted = new Set(selectedTaskIds());
  const ids = [];
  for (const task of weeklyState.tasks) {
    if (!wanted.has(task.id)) continue;
    for (const file of task.files || []) {
      if (weeklyState.readTaskFiles.has(file.id)) ids.push(file.id);
    }
  }
  return ids;
}

function hasReadableFiles() {
  const inTasks = weeklyState.tasks.some((task) => (task.files || []).some((file) => file.readable));
  const inFolders = weeklyState.gitProjects.some((project) => (project.files || []).some((file) => file.readable));
  return inTasks || inFolders;
}

async function loadDateIndex() {
  const payload = await api.weeklyReportDates({
    start: weeklyState.rangeStart,
    end: weeklyState.rangeEnd,
    only_my_commits: weeklyState.onlyMyCommits,
  });
  weeklyState.dateCounts = payload.dates || [];
  weeklyState.savedPrompt = payload.weekly_report_prompt || "";
  if (!weeklyState.prompt) weeklyState.prompt = weeklyState.savedPrompt;
  const settings = await api.settings();
  weeklyState.aiReady = Boolean(settings.ai_ready);
  weeklyState.aiNote = settings.ai_note || "";
  weeklyState.aiLabel = settings.ai_label || "";
  weeklyState.aiViaAgent = settings.ai_source === "agent";
}

function applyPreset(preset) {
  weeklyState.preset = preset;
  const range = preset === "last-week"
    ? lastWeekRange()
    : preset === "last-7"
      ? lastSevenRange()
      : thisWeekRange();
  weeklyState.rangeStart = range.start;
  weeklyState.rangeEnd = range.end;
  weeklyState.selectedDates = weeklyState.dateCounts
    .map((item) => item.date)
    .filter((day) => day >= range.start && day <= range.end);
}

async function reloadTasks(resetSelection = true) {
  const previousTasks = new Set(weeklyState.selectedIds);
  const previousCommits = new Set(weeklyState.selectedCommits);
  const previousFiles = new Set(weeklyState.selectedFiles);
  const payload = await api.weeklyReportTasks({
    dates: weeklyState.selectedDates,
    include_incomplete: weeklyState.includeIncomplete,
    only_my_commits: weeklyState.onlyMyCommits,
  });
  weeklyState.tasks = payload.tasks || [];
  weeklyState.gitProjects = payload.git_projects || [];
  if (resetSelection) {
    weeklyState.selectedIds = new Set(weeklyState.tasks.map((task) => task.id));
    weeklyState.selectedCommits = new Set(allCommitKeys());
    weeklyState.selectedFiles = new Set(allFileKeys());
    weeklyState.readFiles = new Set();
    weeklyState.readTaskFiles = new Set();
    return;
  }
  weeklyState.selectedFiles = new Set(allFileKeys().filter((key) => previousFiles.has(key)));
  weeklyState.selectedIds = new Set(
    weeklyState.tasks.filter((task) => previousTasks.has(task.id)).map((task) => task.id),
  );
  weeklyState.selectedCommits = new Set(
    allCommitKeys().filter((key) => previousCommits.has(key)),
  );
}

function renderWeeklyPage() {
  $("page-title").textContent = "周报";
  $("date-label").textContent = "按完成日期整理";
  const root = $("view-weekly");
  clear(root);
  root.append(renderToolbar());
  const layout = el("div", { className: "weekly-layout" }, [
    renderTaskPanel(),
    renderOutputPanel(),
  ]);
  root.append(layout);
}

function renderToolbar() {
  const card = el("section", { className: "weekly-toolbar" });
  const presets = el("div", { className: "weekly-presets" });
  for (const [key, label] of [["this-week", "本周"], ["last-week", "上周"], ["last-7", "近 7 天"]]) {
    presets.append(el("button", {
      className: `btn btn-ghost${weeklyState.preset === key ? " is-active" : ""}`,
      type: "button",
      text: label,
      onClick: async () => {
        applyPreset(key);
        await refreshTasksAndRender();
      },
    }));
  }
  const start = el("input", { type: "date", "aria-label": "开始日期" });
  const end = el("input", { type: "date", "aria-label": "结束日期" });
  start.value = weeklyState.rangeStart;
  end.value = weeklyState.rangeEnd;
  const applyRange = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "自定义",
    onClick: async () => {
      if (!start.value || !end.value) {
        showToast("请选择起止日期");
        return;
      }
      weeklyState.preset = "custom";
      weeklyState.rangeStart = start.value <= end.value ? start.value : end.value;
      weeklyState.rangeEnd = start.value <= end.value ? end.value : start.value;
      weeklyState.selectedDates = weeklyState.dateCounts
        .map((item) => item.date)
        .filter((day) => day >= weeklyState.rangeStart && day <= weeklyState.rangeEnd);
      await refreshTasksAndRender();
    },
  });
  card.append(presets);
  card.append(el("div", { className: "weekly-range" }, [start, end, applyRange]));
  const capsules = el("div", { className: "weekly-capsules" });
  const rangeDays = new Set(datesInRange(weeklyState.rangeStart, weeklyState.rangeEnd));
  const visible = weeklyState.dateCounts.filter((item) => rangeDays.has(item.date));
  if (!visible.length) {
    capsules.append(el("p", { className: "muted", text: "这个范围内还没有完成记录、提交或文件改动。" }));
  }
  for (const item of visible) {
    const on = weeklyState.selectedDates.includes(item.date);
    capsules.append(el("button", {
      className: `date-chip${on ? " is-on" : ""}`,
      type: "button",
      text: capsuleLabel(item.date, item.count, item.git_count || 0, item.file_count || 0),
      onClick: async () => {
        if (weeklyState.selectedDates.includes(item.date)) {
          weeklyState.selectedDates = weeklyState.selectedDates.filter((day) => day !== item.date);
        } else {
          weeklyState.selectedDates = [...weeklyState.selectedDates, item.date];
        }
        await refreshTasksAndRender();
      },
    }));
  }
  card.append(capsules);
  return card;
}

function renderTaskPanel() {
  const card = el("section", { className: "weekly-card" });
  card.append(el("h2", { text: "待总结事项" }));
  const onlyMine = el("input", { type: "checkbox" });
  onlyMine.checked = weeklyState.onlyMyCommits;
  onlyMine.addEventListener("change", async () => {
    weeklyState.onlyMyCommits = onlyMine.checked;
    await refreshTasksAndRender();
  });
  card.append(el("label", { className: "weekly-incomplete" }, [
    onlyMine,
    el("span", { text: "仅看我的提交" }),
  ]));
  const groups = groupedItems();
  const hasContent = groups.some((group) => group.tasks.length || (group.git && (
    (group.git.commits || []).length || (group.git.files || []).length || group.git.warning
  )));
  if (hasContent && hasReadableFiles()) {
    card.append(el("p", {
      className: "muted weekly-git-label",
      text: "文件默认只用文件名。勾选“读取内容”的 Word、Excel、PPT、文本文件，其文字摘录会随周报材料发给当前 AI。",
    }));
  }
  if (!hasContent) {
    card.append(el("div", { className: "empty" }, [
      el("strong", { text: "没有可总结的完成事项" }),
      el("p", { text: "换一个日期范围，或先在今日页勾选完成。给项目或“无项目”关联文件夹后，对应日期里新建、修改的文件（Git 仓库则是提交）也会出现在这里。" }),
    ]));
  } else {
    for (const group of groups) {
      card.append(renderGroup(group));
    }
  }
  if (!groups.some((group) => group.projectId == null)) {
    card.append(renderUnassignedBindRow());
  }
  const incomplete = el("input", { type: "checkbox" });
  incomplete.checked = weeklyState.includeIncomplete;
  incomplete.addEventListener("change", async () => {
    weeklyState.includeIncomplete = incomplete.checked;
    await refreshTasksAndRender(false);
  });
  card.append(el("label", { className: "weekly-incomplete" }, [
    incomplete,
    el("span", { text: "附带当前未完成任务作参考" }),
  ]));
  return card;
}

async function openGroupBinder(group) {
  const refresh = async () => {
    await refreshTasksAndRender();
  };
  if (group.projectId == null) {
    const current = await api.unassignedFolder();
    openFolderBinder(current.path, (path) => api.saveUnassignedFolder(path), refresh);
    return;
  }
  const projects = await api.projects(true);
  const project = projects.find((item) => item.id === group.projectId);
  if (!project) {
    showToast("项目不存在");
    return;
  }
  openFolderBinder(
    project.git_repo_path,
    (path) => api.updateProject(project.id, { git_repo_path: path }),
    refresh,
  );
}

function renderUnassignedBindRow() {
  return el("div", { className: "weekly-unassigned-bind" }, [
    el("span", { className: "muted", text: "没有归入项目的内容，也可以关联一个文件夹" }),
    el("button", {
      className: "btn btn-ghost weekly-bind-btn",
      type: "button",
      text: "关联文件夹",
      onClick: () => openGroupBinder({ projectId: null }),
    }),
  ]);
}

function renderGroup(group) {
  const wrap = el("div", { className: "weekly-group" });
  const commitKeys = ((group.git && group.git.commits) || []).map((commit) => commitKey(group.apiId, commit.hash));
  const fileKeys = ((group.git && group.git.files) || []).map((file) => fileKey(group.apiId, file.rel));
  const allTasksOn = group.tasks.every((task) => weeklyState.selectedIds.has(task.id));
  const allCommitsOn = commitKeys.every((key) => weeklyState.selectedCommits.has(key));
  const allFilesOn = fileKeys.every((key) => weeklyState.selectedFiles.has(key));
  const allOn = (group.tasks.length || commitKeys.length || fileKeys.length)
    ? allTasksOn && allCommitsOn && allFilesOn
    : false;
  const box = el("input", { type: "checkbox" });
  box.checked = allOn;
  box.addEventListener("change", () => {
    for (const task of group.tasks) {
      if (box.checked) weeklyState.selectedIds.add(task.id);
      else weeklyState.selectedIds.delete(task.id);
    }
    for (const key of commitKeys) {
      if (box.checked) weeklyState.selectedCommits.add(key);
      else weeklyState.selectedCommits.delete(key);
    }
    for (const key of fileKeys) {
      if (box.checked) weeklyState.selectedFiles.add(key);
      else weeklyState.selectedFiles.delete(key);
    }
    renderWeeklyPage();
  });
  const bindLabel = group.git && group.git.git_repo_path ? "已关联" : "关联文件夹";
  const collapsed = weeklyState.collapsedGroups.has(group.key);
  const toggle = el("button", {
    className: `weekly-group-toggle${collapsed ? "" : " is-open"}`,
    type: "button",
    "aria-expanded": collapsed ? "false" : "true",
    "aria-label": `${collapsed ? "展开" : "收起"}${group.name}`,
    onClick: () => {
      if (weeklyState.collapsedGroups.has(group.key)) weeklyState.collapsedGroups.delete(group.key);
      else weeklyState.collapsedGroups.add(group.key);
      renderWeeklyPage();
    },
  });
  const headChildren = [
    toggle,
    box,
    el("strong", { text: group.name }),
    el("span", { className: "count muted", text: `${group.tasks.length} 件` }),
  ];
  headChildren.push(el("button", {
    className: "btn btn-ghost weekly-bind-btn",
    type: "button",
    text: bindLabel,
    onClick: () => openGroupBinder(group).catch((error) => showToast(error.message || "操作失败")),
  }));
  wrap.append(el("div", { className: "weekly-group-head" }, headChildren));
  const body = el("div", { className: `weekly-group-body${collapsed ? " hidden" : ""}` });
  if (group.git && group.git.warning) {
    body.append(el("p", { className: "weekly-git-warning muted", text: group.git.warning }));
  }
  for (const task of group.tasks) body.append(renderWeeklyTask(task));
  if (group.git && (group.git.commits || []).length) {
    body.append(el("div", { className: "weekly-git-label muted", text: "Git 提交" }));
    for (const commit of group.git.commits) body.append(renderWeeklyCommit(group.apiId, commit));
  }
  if (group.git && (group.git.files || []).length) {
    body.append(el("div", { className: "weekly-git-label muted", text: "文件夹里新建、修改的文件" }));
    for (const file of group.git.files) body.append(renderWeeklyFile(group.apiId, file));
  }
  wrap.append(body);
  return wrap;
}

function readContentToggle(checked, onChange) {
  const box = el("input", { type: "checkbox" });
  box.checked = checked;
  box.addEventListener("change", () => onChange(box.checked));
  return el("label", { className: "weekly-read-toggle muted" }, [box, el("span", { text: "读取内容" })]);
}

function renderWeeklyTask(task) {
  const box = el("input", { type: "checkbox" });
  box.checked = weeklyState.selectedIds.has(task.id);
  box.addEventListener("change", () => {
    if (box.checked) weeklyState.selectedIds.add(task.id);
    else weeklyState.selectedIds.delete(task.id);
    renderWeeklyPage();
  });
  const meta = [priorityLabel(task.priority)];
  if (task.completed_date) meta.push(task.completed_date);
  const main = [
    el("div", { className: "weekly-task-title", text: task.title }),
    el("div", { className: "weekly-task-meta", text: meta.join(" · ") }),
  ];
  if (task.detail) main.push(el("div", { className: "weekly-task-meta", text: task.detail }));
  const mainNode = el("div", { className: "weekly-task-main" }, main);
  mainNode.addEventListener("click", () => box.click());
  const body = [mainNode];
  for (const file of task.files || []) body.push(renderTaskFile(file));
  return el("div", { className: "weekly-task" }, [box, el("div", {}, body)]);
}

function renderTaskFile(file) {
  const row = el("div", { className: "weekly-file-row" }, [
    el("span", { className: "weekly-file-name", text: file.name }),
    el("span", { className: "muted", text: FILE_SOURCE_LABELS[file.source] || "" }),
  ]);
  if (file.readable) {
    row.append(readContentToggle(weeklyState.readTaskFiles.has(file.id), (on) => {
      if (on) weeklyState.readTaskFiles.add(file.id);
      else weeklyState.readTaskFiles.delete(file.id);
    }));
  }
  return row;
}

function renderWeeklyFile(projectId, file) {
  const key = fileKey(projectId, file.rel);
  const box = el("input", { type: "checkbox" });
  box.checked = weeklyState.selectedFiles.has(key);
  box.addEventListener("change", () => {
    if (box.checked) weeklyState.selectedFiles.add(key);
    else weeklyState.selectedFiles.delete(key);
    renderWeeklyPage();
  });
  const where = file.rel !== file.name ? ` · ${file.rel}` : "";
  const main = el("div", { className: "weekly-task-main" }, [
    el("div", { className: "weekly-task-title", text: file.name }),
    el("div", {
      className: "weekly-task-meta",
      text: `${file.date} · ${FILE_SOURCE_LABELS[file.kind] || "修改"}${where}`,
    }),
  ]);
  main.addEventListener("click", () => box.click());
  const body = [main];
  if (file.readable) {
    body.push(readContentToggle(weeklyState.readFiles.has(key), (on) => {
      if (on) weeklyState.readFiles.add(key);
      else weeklyState.readFiles.delete(key);
    }));
  }
  return el("div", { className: "weekly-task weekly-commit" }, [box, el("div", {}, body)]);
}

function renderWeeklyCommit(projectId, commit) {
  const key = commitKey(projectId, commit.hash);
  const box = el("input", { type: "checkbox" });
  box.checked = weeklyState.selectedCommits.has(key);
  box.addEventListener("change", () => {
    if (box.checked) weeklyState.selectedCommits.add(key);
    else weeklyState.selectedCommits.delete(key);
    renderWeeklyPage();
  });
  const body = [
    el("div", { className: "weekly-task-title", text: commit.subject || "（无提交说明）" }),
    el("div", { className: "weekly-task-meta", text: `${commit.date || ""} · ${commit.short_hash || ""}`.trim() }),
  ];
  if (commit.body) body.push(el("div", { className: "weekly-task-meta", text: commit.body }));
  if (commit.files_summary) {
    const details = el("details", { className: "weekly-git-files" }, [
      el("summary", { text: "改动文件" }),
      el("div", { className: "weekly-task-meta", text: commit.files_summary }),
    ]);
    body.push(details);
  }
  return el("label", { className: "weekly-task weekly-commit" }, [box, el("div", {}, body)]);
}

function renderOutputPanel() {
  const card = el("section", { className: "weekly-card" });
  const promptBox = el("div", { className: "weekly-prompt" });
  const promptInput = el("textarea", { maxlength: "8000", placeholder: PROMPT_PLACEHOLDER });
  promptInput.value = weeklyState.prompt;
  promptInput.addEventListener("input", () => {
    weeklyState.prompt = promptInput.value;
  });
  const toggle = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "收起",
  });
  toggle.addEventListener("click", () => {
    const collapsed = promptBox.classList.toggle("is-collapsed");
    toggle.textContent = collapsed ? "展开" : "收起";
  });
  promptBox.append(el("div", { className: "weekly-prompt-head" }, [
    el("strong", { text: "周报提示词" }),
    el("div", { className: "weekly-actions" }, [
      toggle,
      el("button", {
        className: "btn btn-ghost",
        type: "button",
        text: "保存提示词",
        onClick: async () => {
          try {
            const trimmed = weeklyState.prompt.trim();
            weeklyState.prompt = trimmed;
            promptInput.value = trimmed;
            const saved = await api.saveWeeklyReportPrompt({ weekly_report_prompt: trimmed });
            weeklyState.savedPrompt = saved.weekly_report_prompt;
            weeklyState.prompt = saved.weekly_report_prompt;
            promptInput.value = saved.weekly_report_prompt;
            showToast("提示词已保存");
          } catch (error) {
            showToast(error.message || "保存失败");
          }
        },
      }),
    ]),
  ]));
  promptBox.append(promptInput);
  card.append(promptBox);

  const aiButton = el("button", {
    className: "btn btn-primary",
    type: "button",
    text: "AI 生成周报",
    onClick: () => generate("ai"),
  });
  const plainButton = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "整理原始清单（不调 AI）",
    onClick: () => generate("plain"),
  });
  aiButton.disabled = weeklyState.busy;
  plainButton.disabled = weeklyState.busy;
  const actions = [aiButton, plainButton];
  if (weeklyState.busy) {
    actions.push(el("button", {
      className: "btn btn-ghost",
      type: "button",
      text: "取消生成",
      onClick: cancelGenerate,
    }));
  }
  card.append(el("div", { className: "weekly-actions" }, actions));
  const aiStatus = weeklyState.busy
    ? busyText()
    : (weeklyState.aiViaAgent && weeklyState.aiReady ? `AI 周报由 ${weeklyState.aiLabel} 生成，结果可以直接修改。` : "");
  if (aiStatus) card.append(el("p", { className: "muted weekly-ai-status", text: aiStatus }));

  const output = el("textarea", { className: "weekly-output", placeholder: "生成后的纯文本会出现在这里，可直接修改。" });
  output.value = weeklyState.output;
  output.addEventListener("input", () => {
    weeklyState.output = output.value;
  });
  card.append(output);

  const copyBtn = el("button", { className: "btn btn-ghost", type: "button", text: "一键复制" });
  copyBtn.addEventListener("click", async () => {
    const text = output.value;
    if (!text) {
      showToast("还没有可复制的内容");
      return;
    }
    const copied = await copyPlainText(text, output);
    if (!copied) {
      showToast("复制失败");
      return;
    }
    copyBtn.textContent = "已复制";
    window.setTimeout(() => {
      copyBtn.textContent = "一键复制";
    }, 1500);
  });
  card.append(el("div", { className: "weekly-export" }, [
    copyBtn,
    el("button", {
      className: "btn btn-ghost",
      type: "button",
      text: "导出 .txt",
      onClick: async () => {
        const text = output.value;
        if (!text) {
          showToast("还没有可导出的内容");
          return;
        }
        await exportWeeklyReport(text);
      },
    }),
  ]));
  return card;
}

function downloadWeeklyReportInBrowser(text) {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = el("a", { href: url, download: exportFileName() });
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function desktopExportApi() {
  const exporter = window.pywebview && window.pywebview.api && window.pywebview.api.export_weekly_report;
  return typeof exporter === "function" ? exporter : null;
}

async function resolveDesktopExporter() {
  const ready = desktopExportApi();
  if (ready) return ready;
  if (!window.pywebview) return null;
  await new Promise((resolve) => {
    if (desktopExportApi()) {
      resolve();
      return;
    }
    const timer = window.setTimeout(resolve, 3000);
    window.addEventListener("pywebviewready", () => {
      window.clearTimeout(timer);
      resolve();
    }, { once: true });
  });
  return desktopExportApi();
}

async function exportWeeklyReport(text) {
  const exporter = await resolveDesktopExporter();
  if (!exporter) {
    if (window.pywebview) {
      showToast("导出失败");
      return;
    }
    downloadWeeklyReportInBrowser(text);
    return;
  }
  try {
    const result = await exporter(exportFileName(), text);
    if (result && result.cancelled) {
      showToast("已取消导出");
      return;
    }
    if (!result || !result.ok || !result.path) {
      showToast("导出失败");
      return;
    }
    showToast(`已导出到 ${result.path}`);
  } catch (_error) {
    showToast("导出失败");
  }
}

async function copyPlainText(text, source) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_error) {
      // 浏览器可能拒绝剪贴板权限，改用选区复制
    }
  }
  source.focus();
  source.select();
  try {
    return document.execCommand("copy");
  } catch (_error) {
    return false;
  }
}

async function generate(mode) {
  const ids = selectedTaskIds();
  const gitCommits = selectedGitCommits();
  const folderFiles = selectedFolderFiles();
  if (!ids.length && !gitCommits.length && !folderFiles.length) {
    showToast("请先勾选要总结的事项、提交或文件");
    return;
  }
  if (mode === "ai" && !weeklyState.aiReady) {
    showToast(weeklyState.aiNote || "还没有配置 LLM，请先到设置页填写接口信息");
    return;
  }
  if (weeklyAbort) weeklyAbort.abort();
  weeklyGeneration += 1;
  const token = weeklyGeneration;
  const controller = new AbortController();
  weeklyAbort = controller;
  if (mode === "ai") {
    startBusy();
    renderWeeklyPage();
  }
  const payload = {
    task_ids: ids,
    include_incomplete: weeklyState.includeIncomplete,
    git_commits: gitCommits,
    folder_files: folderFiles,
    task_file_read_ids: selectedTaskFileReads(),
    dates: weeklyState.selectedDates,
    only_my_commits: weeklyState.onlyMyCommits,
    mode,
  };
  if (mode !== "plain") payload.prompt = weeklyState.prompt.trim();
  try {
    const result = await api.generateWeeklyReport(payload, controller.signal);
    if (generateRequestStale(token, controller)) return;
    weeklyState.output = result.text || "";
    if (mode === "ai") weeklyState.savedPrompt = weeklyState.prompt.trim();
    renderWeeklyPage();
  } catch (error) {
    if (generateRequestStale(token, controller) || error.name === "AbortError") return;
    showToast(error.message || "生成失败");
  } finally {
    if (weeklyAbort === controller) {
      weeklyAbort = null;
      if (weeklyState.busy) {
        stopBusy();
        renderWeeklyPage();
      }
    }
  }
}

function cancelGenerate() {
  if (weeklyAbort) {
    weeklyAbort.abort();
    weeklyAbort = null;
  }
  weeklyGeneration += 1;
  if (weeklyState.aiViaAgent) api.aiCancel().catch(() => {});
  stopBusy();
  renderWeeklyPage();
  showToast("已取消生成");
}

async function refreshTasksAndRender(resetSelection = true) {
  try {
    await loadDateIndex();
    const inRange = weeklyState.dateCounts
      .map((item) => item.date)
      .filter((day) => day >= weeklyState.rangeStart && day <= weeklyState.rangeEnd);
    weeklyState.selectedDates = weeklyState.selectedDates.filter((day) => inRange.includes(day));
    if (!weeklyState.selectedDates.length) weeklyState.selectedDates = inRange;
    await reloadTasks(resetSelection);
    renderWeeklyPage();
  } catch (error) {
    showToast(error.message || "加载失败");
  }
}

export async function renderWeeklyReportPage() {
  if (!weeklyState.rangeStart) applyPreset("this-week");
  await loadDateIndex();
  const inRange = weeklyState.dateCounts
    .map((item) => item.date)
    .filter((day) => day >= weeklyState.rangeStart && day <= weeklyState.rangeEnd);
  weeklyState.selectedDates = weeklyState.selectedDates.filter((day) => inRange.includes(day));
  if (!weeklyState.selectedDates.length) weeklyState.selectedDates = inRange;
  await reloadTasks();
  renderWeeklyReportPageSafe();
}

function renderWeeklyReportPageSafe() {
  renderWeeklyPage();
}

export function resetWeeklyReportPage() {
  if (weeklyAbort) {
    weeklyAbort.abort();
    weeklyAbort = null;
  }
  if (weeklyLoadAbort) {
    weeklyLoadAbort.abort();
    weeklyLoadAbort = null;
  }
  weeklyGeneration += 1;
  weeklyState.preset = "this-week";
  weeklyState.rangeStart = "";
  weeklyState.rangeEnd = "";
  weeklyState.selectedDates = [];
  weeklyState.dateCounts = [];
  weeklyState.tasks = [];
  weeklyState.selectedIds = new Set();
  weeklyState.gitProjects = [];
  weeklyState.selectedCommits = new Set();
  weeklyState.selectedFiles = new Set();
  weeklyState.readFiles = new Set();
  weeklyState.readTaskFiles = new Set();
  weeklyState.onlyMyCommits = true;
  weeklyState.includeIncomplete = false;
  weeklyState.prompt = "";
  weeklyState.savedPrompt = "";
  weeklyState.output = "";
  weeklyState.aiReady = false;
  weeklyState.aiNote = "";
  weeklyState.aiLabel = "";
  weeklyState.aiViaAgent = false;
  stopBusy();
  weeklyState.collapsedGroups = new Set();
}
