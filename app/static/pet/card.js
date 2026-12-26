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
let lastAgentPayload = null;
let optionsHarnessId = "";
let optionsLoading = false;
let optionsLoaded = false;
let selectedModel = "";
let selectedEffort = "";
let selectedMode = "agent";
const collapsedJobs = new Set();
const expandedResults = new Set();
const lastJobStatusByKey = {};

function api() {
  return window.pywebview && window.pywebview.api;
}

function $(id) {
  return document.getElementById(id);
}

function setLoggedIn(loggedIn) {
  $("login-hint").hidden = loggedIn;
  if (!loggedIn) {
    $("groups").replaceChildren();
    $("agent-status").hidden = true;
    hideConfirm();
  }
  $("composer").hidden = !loggedIn || Boolean(pendingDispatch);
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
    for (const task of items) section.append(taskBlock(task));
    root.append(section);
  }
}

function taskBlock(task) {
  const block = document.createElement("div");
  block.className = "task-block";
  block.dataset.taskId = String(task.id);
  block.append(taskRow(task));
  return block;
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

function currentRunOptions() {
  return {
    model: $("model-pick").hidden ? "" : ($("model-select").value || ""),
    effort: $("effort-pick").hidden ? "" : ($("effort-select").value || ""),
    mode: $("mode-pick").hidden ? "agent" : ($("mode-select").value || "agent"),
  };
}

function fillChoiceSelect(select, items, selected, followDefault) {
  select.replaceChildren();
  if (followDefault) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "default";
    select.append(option);
  }
  for (const item of items || []) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name || item.id;
    select.append(option);
  }
  const values = Array.from(select.options).map((item) => item.value);
  select.value = values.includes(selected) ? selected : (followDefault ? "" : (values[0] || ""));
}

function applyRunChoices(payload) {
  const models = (payload && payload.models) || [];
  const efforts = (payload && payload.efforts) || [];
  const modes = (payload && payload.modes) || [];
  const selected = (payload && payload.selected) || {};
  selectedModel = selected.model || "";
  selectedEffort = selected.effort || "";
  selectedMode = selected.mode || "agent";
  const supportsModels = Boolean(models.length || efforts.length || modes.length);
  $("model-pick").hidden = !supportsModels;
  $("effort-pick").hidden = !efforts.length;
  $("mode-pick").hidden = !modes.length;
  $("run-picks").hidden = !supportsModels && !efforts.length;
  if (supportsModels) fillChoiceSelect($("model-select"), models, selectedModel, true);
  if (efforts.length) fillChoiceSelect($("effort-select"), efforts, selectedEffort, true);
  if (modes.length) fillChoiceSelect($("mode-select"), modes, selectedMode, false);
  if (supportsModels) selectedModel = $("model-select").value || "";
  if (efforts.length) selectedEffort = $("effort-select").value || "";
  if (modes.length) selectedMode = $("mode-select").value || "agent";
}

function hideRunChoices() {
  $("model-pick").hidden = true;
  $("effort-pick").hidden = true;
  $("mode-pick").hidden = true;
  $("run-picks").hidden = true;
}

async function refreshRunChoices(force) {
  const harnessId = currentHarnessId();
  if (!harnessId) {
    optionsHarnessId = "";
    optionsLoaded = false;
    hideRunChoices();
    return;
  }
  if (optionsLoading && optionsHarnessId === harnessId) return;
  if (!force && optionsLoaded && optionsHarnessId === harnessId) return;
  const client = api();
  if (!client || typeof client.agent_options !== "function") {
    hideRunChoices();
    return;
  }
  optionsLoading = true;
  optionsHarnessId = harnessId;
  optionsLoaded = false;
  try {
    applyRunChoices(await client.agent_options(harnessId));
    optionsLoaded = true;
    refreshConfirmHint();
  } finally {
    optionsLoading = false;
  }
}

async function saveRunChoices() {
  selectedModel = $("model-pick").hidden ? "" : ($("model-select").value || "");
  selectedEffort = $("effort-pick").hidden ? "" : ($("effort-select").value || "");
  selectedMode = $("mode-pick").hidden ? "agent" : ($("mode-select").value || "agent");
  const client = api();
  if (!client || typeof client.select_run_options !== "function") return;
  await client.select_run_options(currentHarnessId(), selectedModel, selectedEffort, selectedMode);
}

function harnessListSignature(harnesses) {
  return harnesses.map((item) => `${item.id}:${item.name}`).join("|");
}

function setAgentHint(text) {
  $("agent-hint").textContent = text || "";
}

function renderHarnessSelect(payload) {
  const available = (payload.harnesses || []).filter((item) => item.available);
  const saved = payload.selected_harness_id || payload.default_harness_id || "";
  if (!selectedHarnessId) selectedHarnessId = saved;
  const selectedStillListed = available.some((item) => item.id === selectedHarnessId);
  if (!selectedStillListed) selectedHarnessId = saved || (available[0] && available[0].id) || "";
  if (selectedHarnessId && !available.some((item) => item.id === selectedHarnessId)) {
    selectedHarnessId = (available[0] && available[0].id) || "";
  }
  const hint = $("agent-hint").textContent;
  if (!available.length) {
    setAgentHint("未检测到可用 Agent。");
  } else if (hint === "未检测到可用 Agent。" || hint === "请先安装并选择一个可用的 Agent。") {
    setAgentHint("");
  }
  const select = $("harness-select");
  const signature = harnessListSignature(available);
  if (signature !== harnessSignature) {
    harnessSignature = signature;
    select.replaceChildren();
    for (const item of available) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.name;
      select.append(option);
    }
  }
  if (selectedHarnessId) select.value = selectedHarnessId;
  if (select.value) selectedHarnessId = select.value;
  $("send-agent").disabled = !available.length;
  refreshRunChoices(false);
}

function jobVisible(job) {
  if (!job) return false;
  return (
    job.status === "running" ||
    job.status === "succeeded" ||
    job.status === "failed" ||
    job.status === "cancelled" ||
    Boolean(job.result)
  );
}

function jobTitle(job) {
  if (job.status === "running") return job.progress || "正在执行…";
  if (job.status === "succeeded") return "已完成";
  if (job.status === "failed" || job.status === "cancelled") {
    return job.detail || job.progress || "执行结束";
  }
  return "还没有在执行的任务。";
}

function rememberJobStatus(key, status) {
  const previous = lastJobStatusByKey[key] || "";
  if (status === "running" && previous !== "running") {
    collapsedJobs.delete(key);
    expandedResults.delete(key);
  }
  if (status !== previous) expandedResults.delete(key);
  lastJobStatusByKey[key] = status || "";
}

function fillStatusPanel(panel, job, key) {
  rememberJobStatus(key, job.status || "");
  const progress = panel.querySelector(".status-progress");
  const result = panel.querySelector(".status-result");
  const cancel = panel.querySelector(".status-cancel");
  const expand = panel.querySelector(".status-expand");
  const copy = panel.querySelector(".status-copy");
  const openBtn = panel.querySelector(".status-open");
  const collapse = panel.querySelector(".status-collapse");
  const collapsed = collapsedJobs.has(key);
  const resultExpanded = expandedResults.has(key);
  progress.textContent = jobTitle(job);
  if (job.result) {
    result.hidden = false;
    result.textContent = job.result;
  } else if (job.status !== "running") {
    result.hidden = true;
    result.textContent = "";
  }
  const hasResult = Boolean(job.result);
  expand.hidden = !hasResult;
  copy.hidden = !hasResult;
  if (openBtn) openBtn.hidden = !job.can_open_session;
  expand.textContent = resultExpanded ? "收起结果" : "展开结果";
  cancel.hidden = job.status !== "running";
  collapse.textContent = collapsed ? "+" : "-";
  collapse.setAttribute("aria-label", collapsed ? "展开运行状态" : "收起运行状态");
  panel.classList.toggle("collapsed", collapsed);
  panel.classList.toggle("expanded", resultExpanded);
  panel.hidden = false;
}

function bindStatusPanel(panel, key) {
  panel.querySelector(".status-collapse").addEventListener("click", () => {
    if (collapsedJobs.has(key)) collapsedJobs.delete(key);
    else collapsedJobs.add(key);
    if (lastAgentPayload) renderAgentUi(lastAgentPayload);
  });
  panel.querySelector(".status-expand").addEventListener("click", () => {
    if (expandedResults.has(key)) expandedResults.delete(key);
    else expandedResults.add(key);
    if (lastAgentPayload) renderAgentUi(lastAgentPayload);
  });
  panel.querySelector(".status-copy").addEventListener("click", async () => {
    await copyResultText(panel.querySelector(".status-result").textContent || "", panel.querySelector(".status-copy"));
  });
  const openBtn = panel.querySelector(".status-open");
  if (openBtn) {
    openBtn.addEventListener("click", async () => {
      await openAgentSession(key, openBtn);
    });
  }
  panel.querySelector(".status-cancel").addEventListener("click", async () => {
    const client = api();
    if (!client) return;
    await client.cancel_agent();
    await refreshAgent();
  });
}

async function openAgentSession(key, button) {
  const client = api();
  if (!client || typeof client.open_agent_session !== "function") return;
  const taskId = key.startsWith("task:") ? Number(key.slice(5)) : 0;
  const result = await client.open_agent_session(taskId);
  if (result && result.ok) return;
  const previous = button.textContent;
  button.textContent = (result && result.detail) || "无法打开";
  setTimeout(() => {
    button.textContent = previous;
  }, 1600);
}

function buildTaskStatusPanel(job, key) {
  const panel = document.createElement("section");
  panel.className = "status task-job";
  panel.innerHTML = `
    <div class="status-head">
      <p class="status-progress"></p>
      <button type="button" class="ghost status-cancel" hidden>取消</button>
      <button type="button" class="ghost status-collapse" aria-label="收起运行状态">-</button>
    </div>
    <pre class="status-result" hidden></pre>
    <div class="status-actions">
      <button type="button" class="ghost status-expand" hidden>展开结果</button>
      <button type="button" class="ghost status-copy" hidden>复制结果</button>
      <button type="button" class="ghost status-open" hidden>在 Agent 中打开</button>
    </div>
  `;
  fillStatusPanel(panel, job, key);
  bindStatusPanel(panel, key);
  return panel;
}

function parkBottomStatus() {
  const panel = $("agent-status");
  const groups = $("groups");
  if (panel && groups && panel.previousElementSibling !== groups) {
    groups.after(panel);
  }
}

function clearTaskJobCards() {
  for (const node of document.querySelectorAll(".task-job")) node.remove();
}

function placeTaskJobCards(payload) {
  const jobs = payload.task_jobs || {};
  for (const [taskId, job] of Object.entries(jobs)) {
    if (!jobVisible(job)) continue;
    if (!/^\d+$/.test(taskId)) continue;
    const block = document.querySelector(`.task-block[data-task-id="${taskId}"]`);
    if (!block) continue;
    block.append(buildTaskStatusPanel(job, `task:${taskId}`));
  }
}

function renderPromptStatus(payload) {
  const job = payload.job || {};
  const panel = $("agent-status");
  const promptJob = job.task_id == null || job.task_id === "";
  if (!promptJob || !jobVisible(job)) {
    panel.hidden = true;
    return;
  }
  fillStatusPanel(panel, job, "prompt");
}

function renderAgentUi(payload) {
  if (!payload) return;
  lastAgentPayload = payload;
  renderHarnessSelect(payload);
  parkBottomStatus();
  clearTaskJobCards();
  placeTaskJobCards(payload);
  renderPromptStatus(payload);
}

async function copyResultText(text, button) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "已复制";
    setTimeout(() => {
      button.textContent = "复制结果";
    }, 1200);
  } catch (_err) {
    button.textContent = "复制失败";
  }
}

async function refreshAgent() {
  const client = api();
  if (!client || typeof client.agent_status !== "function") return;
  renderAgentUi(await client.agent_status());
}

function confirmHintText(cwd) {
  const mode = currentRunOptions().mode;
  const action = mode === "plan" || mode === "ask"
    ? "这次不会改文件。"
    : "并可能改文件、跑命令。";
  return `将以当前用户权限启动 ${harnessName()}，在以下目录执行，${action}\n${cwd}`;
}

function mountRunOptions(target) {
  const options = $("run-options");
  const slot = target === "confirm" ? $("confirm-run-slot") : $("composer-run-slot");
  if (!options || !slot || options.parentElement === slot) return;
  slot.append(options);
}

function refreshConfirmHint() {
  if (!pendingDispatch || $("agent-confirm").hidden) return;
  $("confirm-text").textContent = confirmHintText(pendingDispatch.cwd);
}

function showConfirm(text, prompt, payload) {
  pendingDispatch = payload;
  $("confirm-text").textContent = text;
  $("confirm-prompt").value = prompt || "";
  mountRunOptions("confirm");
  $("agent-confirm").hidden = false;
  $("composer").hidden = true;
  $("confirm-prompt").focus();
}

function hideConfirm() {
  pendingDispatch = null;
  $("confirm-prompt").value = "";
  $("agent-confirm").hidden = true;
  mountRunOptions("composer");
  $("composer").hidden = $("login-hint").hidden === false;
}

function showBottomMessage(text) {
  parkBottomStatus();
  $("agent-progress").textContent = text;
  $("agent-status").hidden = false;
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
  return (option && option.textContent) || "Agent";
}

async function beginTaskDispatch(task) {
  const client = api();
  if (!client) return;
  if ($("send-agent").disabled) {
    setAgentHint("请先安装并选择一个可用的 Agent。");
    return;
  }
  const prepared = await client.prepare_task(task.id);
  if (!prepared || !prepared.ok) {
    showBottomMessage((prepared && prepared.detail) || "无法派发");
    return;
  }
  const cwd = await ensureWorkdir(prepared.cwd);
  if (!cwd) return;
  showConfirm(
    confirmHintText(cwd),
    prepared.prompt || `任务：${task.title}`,
    { kind: "task", taskId: task.id, cwd, harnessId: currentHarnessId(), options: currentRunOptions() },
  );
}

async function beginPromptDispatch(text) {
  if ($("send-agent").disabled) {
    setAgentHint("请先安装并选择一个可用的 Agent。");
    return;
  }
  const cwd = await ensureWorkdir("");
  if (!cwd) return;
  showConfirm(
    confirmHintText(cwd),
    text,
    { kind: "prompt", cwd, harnessId: currentHarnessId(), options: currentRunOptions() },
  );
}

async function confirmDispatch() {
  const client = api();
  const pending = pendingDispatch;
  const prompt = $("confirm-prompt").value.trim();
  if (!pending) return;
  if (!prompt) return;
  const harnessId = currentHarnessId();
  const options = currentRunOptions();
  hideConfirm();
  if (!client) return;
  let result;
  if (pending.kind === "task") {
    result = await client.dispatch_task(
      pending.taskId,
      harnessId,
      pending.cwd,
      prompt,
      options,
    );
  } else {
    result = await client.dispatch_prompt(
      prompt,
      pending.cwd,
      harnessId,
      options,
    );
  }
  if (!result || !result.ok) {
    showBottomMessage((result && result.detail) || "派发失败");
    return;
  }
  if (pending.kind === "prompt") {
    $("composer-text").value = "";
    resizeComposer();
    await refresh();
    return;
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
    setAgentHint(result.detail);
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
  try {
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
    const clientAgent = api();
    if (clientAgent && typeof clientAgent.agent_status === "function") {
      lastAgentPayload = await clientAgent.agent_status();
    }
    parkBottomStatus();
    if (lastAgentPayload) renderHarnessSelect(lastAgentPayload);
    renderBoard(board);
    if (lastAgentPayload) renderAgentUi(lastAgentPayload);
  } catch (_err) {
    return;
  }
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
  bindStatusPanel($("agent-status"), "prompt");
  $("harness-select").addEventListener("change", async (event) => {
    selectedHarnessId = event.target.value;
    const client = api();
    if (client && typeof client.select_agent === "function") {
      await client.select_agent(selectedHarnessId);
    }
    await refreshAgent();
    await refreshRunChoices(true);
    refreshConfirmHint();
  });
  $("mode-select").addEventListener("change", async () => {
    await saveRunChoices();
    refreshConfirmHint();
  });
  $("model-select").addEventListener("change", saveRunChoices);
  $("effort-select").addEventListener("change", saveRunChoices);
  resizeComposer();
}

window.addEventListener("pywebviewready", () => {
  bindUi();
  refresh();
  setInterval(refresh, REFRESH_MS);
});
