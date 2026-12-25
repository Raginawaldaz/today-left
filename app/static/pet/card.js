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
const COMPOSER_MIN_PX = 52;
const COMPOSER_MAX_PX = 168;

let profileRevision = -1;
let pendingDispatch = null;
let selectedHarnessId = "";
let harnessSignature = "";
let resultExpanded = false;
let lastJobStatus = "";

function api() {
  return window.pywebview && window.pywebview.api;
}

function $(id) {
  return document.getElementById(id);
}

function setLoggedIn(loggedIn) {
  $("login-hint").hidden = loggedIn;
  $("composer").hidden = !loggedIn;
  if (!loggedIn) {
    $("groups").replaceChildren();
    $("agent-status").hidden = true;
    $("agent-confirm").hidden = true;
  }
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
    empty.textContent = "今天还是空的，在下方记一笔。";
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
  send.disabled = !$("send-agent") || $("send-agent").disabled;
  send.addEventListener("click", () => beginTaskDispatch(task));
  row.append(box, title, send);
  return row;
}

function currentHarnessId() {
  const select = $("harness-select");
  if (select && select.value) return select.value;
  return selectedHarnessId;
}

function harnessListSignature(harnesses) {
  return harnesses
    .map((item) => `${item.id}:${item.available ? 1 : 0}:${item.name}`)
    .join("|");
}

function renderHarnessSelect(payload) {
  const harnesses = payload.harnesses || [];
  const available = harnesses.filter((item) => item.available);
  const saved = payload.selected_harness_id || payload.default_harness_id || "";
  if (!selectedHarnessId) selectedHarnessId = saved;
  const selectedStillListed = harnesses.some((item) => item.id === selectedHarnessId);
  if (!selectedStillListed) selectedHarnessId = saved || (available[0] && available[0].id) || "";
  const current =
    harnesses.find((item) => item.id === selectedHarnessId) || available[0] || harnesses[0];
  const hint = $("agent-hint");
  if (!available.length) {
    hint.textContent = (current && current.install_hint) || "未检测到可用 Agent。";
  } else if (current && !current.available) {
    hint.textContent = current.install_hint || current.note || "";
  } else {
    hint.textContent = current ? current.note : "";
  }
  const select = $("harness-select");
  const signature = harnessListSignature(harnesses);
  if (signature !== harnessSignature) {
    harnessSignature = signature;
    select.replaceChildren();
    for (const item of harnesses) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.available ? item.name : `${item.name}（未安装）`;
      option.disabled = !item.available;
      select.append(option);
    }
  }
  if (current) select.value = current.available ? current.id : available[0] ? available[0].id : current.id;
  if (select.value) selectedHarnessId = select.value;
  $("send-agent").disabled = !available.length;
}

function renderAgentStatus(payload) {
  if (!payload) return;
  renderHarnessSelect(payload);
  const job = payload.job || {};
  const panel = $("agent-status");
  const progress = $("agent-progress");
  const result = $("agent-result");
  const cancel = $("agent-cancel");
  const expand = $("agent-expand");
  const copy = $("agent-copy");
  const busy = job.status === "running" || job.status === "succeeded" || job.status === "failed" || job.status === "cancelled";
  panel.hidden = !busy && !job.result;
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
  if (job.status !== lastJobStatus) {
    resultExpanded = false;
    lastJobStatus = job.status || "";
  }
  panel.classList.toggle("expanded", resultExpanded);
  const hasResult = Boolean(job.result);
  expand.hidden = !hasResult;
  copy.hidden = !hasResult;
  expand.textContent = resultExpanded ? "收起结果" : "展开结果";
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

function harnessName() {
  const select = $("harness-select");
  const option = select && select.selectedOptions[0];
  return (option && option.textContent.replace("（未安装）", "")) || "Agent";
}

async function beginTaskDispatch(task) {
  const client = api();
  if (!client) return;
  if ($("send-agent").disabled) {
    $("agent-hint").textContent = "请先安装并选择一个可用的 Agent。";
    return;
  }
  const prepared = await client.prepare_task(task.id);
  if (!prepared || !prepared.ok) {
    $("agent-progress").textContent = (prepared && prepared.detail) || "无法派发";
    $("agent-status").hidden = false;
    return;
  }
  const cwd = await ensureWorkdir(prepared.cwd);
  if (!cwd) return;
  showConfirm(
    `将以当前用户权限启动 ${harnessName()}，在以下目录执行，并可能改文件、跑命令：\n${cwd}\n任务：${task.title}`,
    { kind: "task", taskId: task.id, cwd, harnessId: currentHarnessId() },
  );
}

async function beginPromptDispatch(text) {
  if ($("send-agent").disabled) {
    $("agent-hint").textContent = "请先安装并选择一个可用的 Agent。";
    return;
  }
  const cwd = await ensureWorkdir("");
  if (!cwd) return;
  showConfirm(
    `将以当前用户权限启动 ${harnessName()}，在以下目录执行，并可能改文件、跑命令：\n${cwd}\n内容：${text}`,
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
    $("agent-status").hidden = false;
  } else if (pending.kind === "prompt") {
    $("composer-text").value = "";
    resizeComposer();
  }
  await refreshAgent();
}

async function saveTask() {
  const input = $("composer-text");
  const title = input.value.trim();
  const client = api();
  if (!title || !client) return;
  const result = await client.quick_add(title);
  if (result && result.ok) {
    input.value = "";
    resizeComposer();
  } else if (result && result.detail) {
    $("agent-hint").textContent = result.detail;
  }
  await refresh();
}

function resizeComposer() {
  const input = $("composer-text");
  input.style.height = "auto";
  const next = Math.min(COMPOSER_MAX_PX, Math.max(COMPOSER_MIN_PX, input.scrollHeight));
  input.style.height = `${next}px`;
}

function composerKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return;
  if (event.key !== "Enter") return;
  if (event.shiftKey) return;
  event.preventDefault();
  if (event.ctrlKey || event.metaKey) {
    const text = $("composer-text").value.trim();
    if (text) beginPromptDispatch(text);
    return;
  }
  saveTask();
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
  await refreshAgent();
  renderBoard(board);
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
  $("save-task").addEventListener("click", () => {
    saveTask();
  });
  $("send-agent").addEventListener("click", () => {
    const text = $("composer-text").value.trim();
    if (text) beginPromptDispatch(text);
  });
  $("composer-text").addEventListener("input", resizeComposer);
  $("composer-text").addEventListener("keydown", composerKeydown);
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
  $("agent-expand").addEventListener("click", () => {
    resultExpanded = !resultExpanded;
    $("agent-status").classList.toggle("expanded", resultExpanded);
    $("agent-expand").textContent = resultExpanded ? "收起结果" : "展开结果";
  });
  $("agent-copy").addEventListener("click", async () => {
    const text = $("agent-result").textContent || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      $("agent-copy").textContent = "已复制";
      setTimeout(() => {
        $("agent-copy").textContent = "复制结果";
      }, 1200);
    } catch (_err) {
      $("agent-copy").textContent = "复制失败";
    }
  });
  $("harness-select").addEventListener("change", async (event) => {
    selectedHarnessId = event.target.value;
    const client = api();
    if (client && typeof client.select_agent === "function") {
      await client.select_agent(selectedHarnessId);
    }
    await refreshAgent();
  });
  resizeComposer();
}

window.addEventListener("pywebviewready", () => {
  bindUi();
  refresh();
  setInterval(refresh, REFRESH_MS);
});
