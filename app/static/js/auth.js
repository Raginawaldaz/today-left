import { api } from "./api.js";
import { $ } from "./ui.js";

let mode = "login";

function setMode(next) {
  mode = next;
  const registering = mode === "register";
  $("auth-title").textContent = registering ? "注册账户" : "登录";
  $("auth-submit").textContent = registering ? "注册并进入" : "登录";
  $("auth-tab-login").classList.toggle("is-active", !registering);
  $("auth-tab-register").classList.toggle("is-active", registering);
  $("auth-confirm-wrap").classList.toggle("hidden", !registering);
  $("auth-remember-wrap").classList.toggle("hidden", registering);
  $("auth-password").autocomplete = registering ? "new-password" : "current-password";
  $("auth-error").classList.add("hidden");
}

function showError(message) {
  const node = $("auth-error");
  node.textContent = message;
  node.classList.remove("hidden");
}

function desktopRememberedMethod() {
  const method = window.pywebview && window.pywebview.api && window.pywebview.api.remembered_login;
  return typeof method === "function" ? method : null;
}

async function resolveDesktopRememberedMethod() {
  const ready = desktopRememberedMethod();
  if (ready) return ready;
  await new Promise((resolve) => {
    if (desktopRememberedMethod()) {
      resolve();
      return;
    }
    const timer = window.setTimeout(resolve, 3000);
    window.addEventListener("pywebviewready", () => {
      window.clearTimeout(timer);
      resolve();
    }, { once: true });
  });
  return desktopRememberedMethod();
}

async function fillRemembered() {
  $("auth-remember").checked = false;
  $("auth-password").value = "";
  try {
    const desktopMethod = await resolveDesktopRememberedMethod();
    const remembered = desktopMethod
      ? await desktopMethod()
      : await api.rememberedLogin();
    if (!remembered || !remembered.remembered) return;
    $("auth-username").value = remembered.username || "";
    if (desktopMethod) {
      $("auth-password").value = remembered.password || "";
    }
    $("auth-remember").checked = true;
  } catch (_error) {
    $("auth-remember").checked = false;
  }
}

export async function showAuthScreen(hasAccounts) {
  $("auth-screen").classList.remove("hidden");
  $("app").classList.add("hidden");
  $("auth-username").value = "";
  $("auth-password").value = "";
  $("auth-confirm").value = "";
  setMode(hasAccounts ? "login" : "register");
  if (mode === "login") await fillRemembered();
  $("auth-username").focus();
}

export function hideAuthScreen(username) {
  $("auth-screen").classList.add("hidden");
  $("app").classList.remove("hidden");
  $("account-name").textContent = username || "";
  $("brand-name").textContent = username || "today-left";
}

export function bindAuth(onSuccess) {
  $("auth-tab-login").addEventListener("click", async () => {
    setMode("login");
    $("auth-username").value = "";
    $("auth-password").value = "";
    $("auth-confirm").value = "";
    await fillRemembered();
  });
  $("auth-tab-register").addEventListener("click", () => {
    setMode("register");
    $("auth-username").value = "";
    $("auth-password").value = "";
    $("auth-confirm").value = "";
    $("auth-remember").checked = false;
  });
  $("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const username = $("auth-username").value.trim();
    const password = $("auth-password").value;
    const passwordConfirm = $("auth-confirm").value;
    if (!username || !password) {
      showError("请填写用户名和密码");
      return;
    }
    try {
      const result = mode === "register"
        ? await api.register({
          username,
          password,
          password_confirm: passwordConfirm,
          remember: false,
        })
        : await api.login({
          username,
          password,
          remember: $("auth-remember").checked,
        });
      hideAuthScreen(result.username);
      await onSuccess(result);
    } catch (error) {
      showError(error.message || "登录失败");
    }
  });
}
