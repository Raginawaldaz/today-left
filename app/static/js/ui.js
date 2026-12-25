const PRIORITY_LABEL = { high: "高优先级", medium: "中优先级", low: "低优先级" };

export function $(id) {
  return document.getElementById(id);
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "className") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (value !== undefined && value !== null) node.setAttribute(key, String(value));
  }
  for (const child of children) {
    if (child == null) continue;
    node.append(child);
  }
  return node;
}

export function localTodayIso() {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
}

export function formatStampDate(iso) {
  if (!iso) return "";
  return String(iso).slice(0, 10);
}

export function formatDateLabel(iso) {
  const date = new Date(`${iso}T00:00:00`);
  const week = ["日", "一", "二", "三", "四", "五", "六"][date.getDay()];
  return `${date.getMonth() + 1}月${date.getDate()}日 星期${week}`;
}

export function formatDue(iso, today, dueTime) {
  if (!iso) return "";
  let label = "今天到期";
  if (iso !== today) {
    const date = new Date(`${iso}T00:00:00`);
    label = `${date.getMonth() + 1}月${date.getDate()}日`;
  }
  if (dueTime) return `${label} ${dueTime}`;
  return label;
}

export function priorityLabel(priority) {
  return PRIORITY_LABEL[priority] || "中优先级";
}

let toastTimer = 0;
export function showToast(message, actionLabel, onAction) {
  const toast = $("toast");
  clear(toast);
  toast.append(el("span", { text: message }));
  if (actionLabel && onAction) {
    toast.append(el("button", {
      type: "button",
      text: actionLabel,
      onClick: async () => {
        hideToast();
        await onAction();
      },
    }));
  }
  toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.add("hidden"), 5000);
}

export function hideToast() {
  $("toast").classList.add("hidden");
}
