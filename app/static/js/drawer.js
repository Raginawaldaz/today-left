import { $, clear, el } from "./ui.js";

export function openDrawer(title, bodyNodes, actions = []) {
  const drawer = $("drawer");
  const backdrop = $("drawer-backdrop");
  clear(drawer);
  drawer.append(el("h2", { text: title }));
  for (const node of bodyNodes) drawer.append(node);
  if (actions.length) {
    drawer.append(el("div", { className: "drawer-actions" }, actions));
  }
  drawer.classList.remove("hidden");
  drawer.setAttribute("aria-hidden", "false");
  backdrop.classList.remove("hidden");
}

export function drawerOpen() {
  return !$("drawer").classList.contains("hidden");
}

export function drawerTitle() {
  const heading = $("drawer").querySelector("h2");
  return heading ? heading.textContent : "";
}

export function closeDrawer() {
  $("drawer").classList.add("hidden");
  $("drawer").setAttribute("aria-hidden", "true");
  $("drawer-backdrop").classList.add("hidden");
  window.dispatchEvent(new Event("today-left:drawer-closed"));
}

export function field(label, input) {
  return el("div", { className: "field" }, [el("label", { text: label }), input]);
}
