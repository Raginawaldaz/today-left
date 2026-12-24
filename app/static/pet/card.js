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

function api() {
  return window.pywebview && window.pywebview.api;
}

function $(id) {
  return document.getElementById(id);
}

function setLoggedIn(loggedIn) {
  $("login-hint").hidden = loggedIn;
  $("quick-form").hidden = !loggedIn;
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
  const row = document.createElement("label");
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
  row.append(box, title);
  return row;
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
}

window.addEventListener("pywebviewready", () => {
  bindUi();
  refresh();
  setInterval(refresh, REFRESH_MS);
});
