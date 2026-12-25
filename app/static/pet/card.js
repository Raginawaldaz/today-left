const GROUPS = [
  { key: "overdue", title: "已逾期" },
  { key: "due_today", title: "今天到期" },
  { key: "in_progress", title: "进行中" },
  { key: "later", title: "以后" },
  { key: "done_today", title: "今天已完成" },
];

const REFRESH_MS = 1500;
const DEFAULT_AVATAR = "/static/pet/sheep_menubar.png";
const DEFAULT_PET_NAME = "小羊";

let profileRevision = -1;
let pendingDispatch = null;
let selectedHarnessId = "";

function api() {
  return window.pywebview && window.pywebview.api;
}

function $(id) {
  return document.getElementById(id);
}

function setLoggedIn(loggedIn) {
  $("login-hint").hidden = loggedIn;
  $("quick-form").hidden = !loggedIn;
  $("agent-panel").hidden = !loggedIn;
  if (!loggedIn) $("groups").replaceChildren();
}

function applyProfile(profile) {
  if (!profile) return;
  profileRevision = profile.revision;
  if (!("name" in profile) && !("avatar" in profile)) return;
  const name = profile.name || DEFAULT_PET_NAME;
  $("login-hint").textContent = `请先在主窗口登录，${name}才能看到你的清单。`;
  $("card-avatar").src = profile.avatar || DEFAULT_AVATAR;
}

async function refreshProfile() {
  const client = api();
  if (!client || typeof client.profile !== "function") return;
  applyProfile(await client.profile(profileRevision));
}

function renderBoard(board) {
  const remaining = board.counts ? board.counts.remaining : 0;
  $("card-title").textContent = remaining === 0 ? "今日已清空" : `今天还差 ${remaining} 件`;
  $("card-sub").textContent = board.today || "";
  const root = $("groups");
  root.replaceChildren();
  const hasAny = GROUPS.some((group) => (board[group.key] || []).length > 0);
  if (!hasAny) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "今天还是空的，在上方记一笔。";
    root.append(empty);
    return;
  }
  for (const group of GROUPS) {
    const items = board[group.key] || [];
    if (!items.length) continue;
    const section = document.createElement("section");
    section.className = "group";
    const heading = document.createElement("h2");
    heading.textContent = `${group.title} (${items.length})`;
    section.append(heading);
    for (const task of items) section.append(taskRow(task));
    root.append(section);
  }
}

function taskRow(task) {
  const row = document.createElement("div");
  row.className = task.status === "done" ? "task done" : "task";
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = task.status === "done";
  box.addEventListener("change", async () => {
    const client = api();
    if (!client) return;
    await client.set_done(task.id, box.checked);
    await refresh();
  });
  const title = document.createElement("span");
  title.textContent = task.title;
  const send = document.createElement("button");
  send.type = "button";
  send.className = "task-send";
  send.textContent = "交给它";
  send.addEventListener("click", () => beginTaskDispatch(task));
  row.append(box, title, send);
  return row;
}

function currentHarnessId() {
  const select = $("harness-select");
  if (select && !select.hidden && select.value) return select.value;
  return selectedHarnessId;
}

function renderAgentStatus(payload) {
  if (!payload) return;
  const harnesses = payload.harnesses || [];
  const available = harnesses.filter((item) => item.available);
  selectedHarnessId = payload.default_harness_id || (available[0] && available[0].id) || "";
  const current = harnesses.find((item) => item.id === currentHarnessId()) || available[0] || harnesses[0];
  $("agent-name").textContent = current ? current.name : "未检测到";
  const hint = $("agent-hint");
  if (!available.length) {
    hint.textContent = (harnesses[0] && harnesses[0].install_hint) || "未检测到可用 Agent。";
  } else {
    hint.textContent = current ? current.note : "";
  }
  const row = $("harness-row");
  const select = $("harness-select");
  if (available.length > 1) {
    row.hidden = false;
    select.replaceChildren();
    for (const item of available) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.name;
      select.append(option);
    }
    select.value = currentHarnessId() || available[0].id;
  } else {
    row.hidden = true;
  }
  const job = payload.job || {};
  const progress = $("agent-progress");
  const result = $("agent-result");
  const cancel = $("agent-cancel");
  if (job.status === "running") {
    progress.textContent = job.progress || "正在执行…";
  } else if (job.status === "succeeded") {
    progress.textContent = "已完成";
  } else if (job.status === "failed" || job.status === "cancelled") {
    progress.textContent = job.detail || job.progress || "执行结束";
  } else {
    progress.textContent = "还没有在执行的任务。";
  }
  if (job.result) {
    result.hidden = false;
    result.textContent = job.result;
  } else if (job.status !== "running") {
    result.hidden = true;
    result.textContent = "";
  }
  cancel.hidden = job.status !== "running";
}

async function refreshAgent() {
  const client = api();
  if (!client || typeof client.agent_status !== "function") return;
  renderAgentStatus(await client.agent_status());
}

function showConfirm(text, payload) {
  pendingDispatch = payload;
  $("confirm-text").textContent = text;
  $("agent-confirm").hidden = false;
}

function hideConfirm() {
  pendingDispatch = null;
  $("agent-confirm").hidden = true;
}

async function ensureWorkdir(cwd) {
  if (cwd) return cwd;
  const client = api();
  if (!client) return "";
  const picked = await client.choose_workdir();
  if (!picked || !picked.ok) return "";
  return picked.path || "";
}

async function beginTaskDispatch(task) {
  const client = api();
  if (!client) return;
  const prepared = await client.prepare_task(task.id);
  if (!prepared || !prepared.ok) {
    $("agent-progress").textContent = (prepared && prepared.detail) || "无法派发";
    return;
  }
  const cwd = await ensureWorkdir(prepared.cwd);
  if (!cwd) return;
  const harnessName = $("agent-name").textContent || "Agent";
  showConfirm(
    `将以当前用户权限启动 ${harnessName}，在以下目录执行，并可能改文件、跑命令：\n${cwd}\n任务：${task.title}`,
    { kind: "task", taskId: task.id, cwd, harnessId: currentHarnessId() },
  );
}

async function beginPromptDispatch(text) {
  const cwd = await ensureWorkdir("");
  if (!cwd) return;
  const harnessName = $("agent-name").textContent || "Agent";
  showConfirm(
    `将以当前用户权限启动 ${harnessName}，在以下目录执行，并可能改文件、跑命令：\n${cwd}\n内容：${text}`,
    { kind: "prompt", text, cwd, harnessId: currentHarnessId() },
  );
}

async function confirmDispatch() {
  const client = api();
  const pending = pendingDispatch;
  hideConfirm();
  if (!client || !pending) return;
  let result;
  if (pending.kind === "task") {
    result = await client.dispatch_task(pending.taskId, pending.harnessId, pending.cwd);
  } else {
    result = await client.dispatch_prompt(pending.text, pending.cwd, pending.harnessId);
  }
  if (!result || !result.ok) {
    $("agent-progress").textContent = (result && result.detail) || "派发失败";
  } else if (pending.kind === "prompt") {
    $("agent-prompt").value = "";
  }
  await refreshAgent();
}

async function refresh() {
  const client = api();
  if (!client) return;
  await refreshProfile();
  const board = await client.snapshot();
  if (!board || !board.logged_in) {
    setLoggedIn(false);
    $("card-title").textContent = "请先登录";
    $("card-sub").textContent = "主窗口登录后可见";
    return;
  }
  setLoggedIn(true);
  renderBoard(board);
  await refreshAgent();
}

function bindUi() {
  $("open-main").addEventListener("click", () => {
    const client = api();
    if (client) client.open_main();
  });
  $("close-card").addEventListener("click", () => {
    const client = api();
    if (client) client.close_card();
  });
  $("quick-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("quick-title");
    const title = input.value.trim();
    const client = api();
    if (!title || !client) return;
    const result = await client.quick_add(title);
    if (result && result.ok) input.value = "";
    await refresh();
  });
  $("agent-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("agent-prompt");
    const text = input.value.trim();
    if (!text) return;
    await beginPromptDispatch(text);
  });
  $("confirm-cancel").addEventListener("click", hideConfirm);
  $("confirm-ok").addEventListener("click", () => {
    confirmDispatch();
  });
  $("agent-cancel").addEventListener("click", async () => {
    const client = api();
    if (!client) return;
    await client.cancel_agent();
    await refreshAgent();
  });
  $("harness-select").addEventListener("change", (event) => {
    selectedHarnessId = event.target.value;
  });
}

window.addEventListener("pywebviewready", () => {
  bindUi();
  refresh();
  setInterval(refresh, REFRESH_MS);
});
