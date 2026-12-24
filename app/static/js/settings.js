import { api } from "./api.js";
import { $, clear, el, showToast } from "./ui.js";

export async function renderSettingsPage() {
  $("page-title").textContent = "设置";
  $("date-label").textContent = "LLM 为可选功能";
  const root = $("view-settings");
  clear(root);

  const prefs = await api.desktopPrefs().catch(() => ({ pet_enabled: true }));
  const petCard = el("section", { className: "settings-card" });
  petCard.append(el("h2", { text: "桌宠" }));
  petCard.append(el("p", {
    className: "muted",
    text: "打开后，桌面右下角会显示小羊。关闭后小羊不会出现，托盘里也不再提供显示或隐藏。",
  }));
  const petEnabled = el("input", { type: "checkbox" });
  petEnabled.checked = prefs.pet_enabled !== false;
  petCard.append(el("label", { className: "check-row" }, [
    petEnabled,
    el("span", { text: "打开桌宠" }),
  ]));
  petEnabled.addEventListener("change", async () => {
    const wanted = petEnabled.checked;
    try {
      const saved = await api.saveDesktopPrefs({ pet_enabled: wanted });
      petEnabled.checked = Boolean(saved.pet_enabled);
      await applyDesktopPetEnabled(Boolean(saved.pet_enabled));
      showToast(saved.pet_enabled ? "已打开桌宠" : "已关闭桌宠");
    } catch (error) {
      petEnabled.checked = !wanted;
      showToast(error.message || "保存失败");
    }
  });
  root.append(petCard);

  const current = await api.settings();
  const card = el("section", { className: "settings-card" });
  card.append(el("p", {
    className: "muted",
    text: "不配置也可以手动管理清单。配置后，智能录入会把文字、截图和已有项目名发给你填写的服务商。",
  }));

  const url = el("input", { type: "url", maxlength: "300", placeholder: "https://api.openai.com/v1" });
  url.value = current.llm_base_url || "";
  const key = el("input", {
    type: "password",
    maxlength: "300",
    placeholder: current.llm_key_set ? "已保存，留空则保持不变" : "API Key",
    autocomplete: "off",
  });
  const model = el("input", { type: "text", maxlength: "120", placeholder: "模型名" });
  model.value = current.llm_model || "";
  const vision = el("input", { type: "checkbox" });
  vision.checked = Boolean(current.llm_supports_vision);

  card.append(field("接口地址", url));
  card.append(field("API Key", key));
  card.append(field("模型名", model));
  const visionRow = el("label", { className: "check-row" }, [vision, el("span", { text: "该模型支持图片输入" })]);
  card.append(visionRow);

  const status = el("p", {
    className: "muted",
    text: current.llm_configured ? "当前已配置，可以使用智能录入。" : "当前未配置，智能录入不可用。",
  });
  card.append(status);

  const presets = el("div", { className: "preset-row" }, [
    presetButton("OpenAI", "https://api.openai.com/v1", url),
    presetButton("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", url),
    presetButton("本地 Ollama", "http://localhost:11434/v1", url),
  ]);
  card.append(presets);

  const gitNames = el("textarea", {
    maxlength: "2000",
    placeholder: "例如：Reynolds, zhangsan",
  });
  gitNames.value = current.git_author_names || "";
  const gitEmails = el("textarea", {
    maxlength: "2000",
    placeholder: "例如：me@example.com",
  });
  gitEmails.value = current.git_author_emails || "";

  card.append(el("div", { className: "hero-actions" }, [
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "保存设置",
      onClick: async () => {
        const payload = {
          llm_base_url: url.value.trim(),
          llm_model: model.value.trim(),
          llm_supports_vision: vision.checked,
          git_author_names: gitNames.value.trim(),
          git_author_emails: gitEmails.value.trim(),
        };
        if (key.value.trim()) payload.llm_api_key = key.value.trim();
        try {
          const saved = await api.saveSettings(payload);
          key.value = "";
          key.placeholder = saved.llm_key_set ? "已保存，留空则保持不变" : "API Key";
          status.textContent = saved.llm_configured ? "当前已配置，可以使用智能录入。" : "当前未配置，智能录入不可用。";
          gitNames.value = saved.git_author_names || "";
          gitEmails.value = saved.git_author_emails || "";
          showToast("设置已保存");
        } catch (error) {
          showToast(error.message || "保存失败");
        }
      },
    }),
    el("button", {
      className: "btn btn-ghost",
      type: "button",
      text: "清除配置",
      onClick: async () => {
        try {
          await api.saveSettings({
            llm_base_url: "",
            llm_api_key: "",
            llm_model: "",
            llm_supports_vision: false,
          });
          await renderSettingsPage();
          showToast("已清除 LLM 配置");
        } catch (error) {
          showToast(error.message || "清除失败");
        }
      },
    }),
  ]));

  root.append(card);

  const gitCard = el("section", { className: "settings-card" });
  gitCard.append(el("h2", { text: "Git 作者信息（可选）" }));
  gitCard.append(el("p", {
    className: "muted",
    text: "支持多个，逗号或换行分隔；匹配到任意一项即视为你的提交；留空时自动读取仓库本地配置。",
  }));
  gitCard.append(field("Git 用户名 / ID", gitNames));
  gitCard.append(field("Git 邮箱", gitEmails));
  gitCard.append(el("div", { className: "hero-actions" }, [
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "保存 Git 作者信息",
      onClick: async () => {
        try {
          const saved = await api.saveSettings({
            llm_base_url: url.value.trim(),
            llm_model: model.value.trim(),
            llm_supports_vision: vision.checked,
            git_author_names: gitNames.value.trim(),
            git_author_emails: gitEmails.value.trim(),
          });
          gitNames.value = saved.git_author_names || "";
          gitEmails.value = saved.git_author_emails || "";
          showToast("Git 作者信息已保存");
        } catch (error) {
          showToast(error.message || "保存失败");
        }
      },
    }),
  ]));
  root.append(gitCard);
}

function field(label, input) {
  return el("div", { className: "field" }, [el("label", { text: label }), input]);
}

function presetButton(label, value, urlInput) {
  return el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: label,
    onClick: () => {
      urlInput.value = value;
    },
  });
}

function desktopPetApi() {
  const setter = window.pywebview && window.pywebview.api && window.pywebview.api.set_pet_enabled;
  return typeof setter === "function" ? setter : null;
}

async function resolveDesktopPetApi() {
  const ready = desktopPetApi();
  if (ready) return ready;
  if (!window.pywebview) return null;
  await new Promise((resolve) => {
    if (desktopPetApi()) {
      resolve();
      return;
    }
    const timer = window.setTimeout(resolve, 3000);
    window.addEventListener("pywebviewready", () => {
      window.clearTimeout(timer);
      resolve();
    }, { once: true });
  });
  return desktopPetApi();
}

async function applyDesktopPetEnabled(enabled) {
  const setter = await resolveDesktopPetApi();
  if (!setter) return;
  await setter(enabled);
}
