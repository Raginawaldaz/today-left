import { api } from "./api.js";
import { mountPetAppearance } from "./pet_settings.js";
import { $, clear, el, showToast } from "./ui.js";

const PET_SIZE_DEFAULT = 84;
const PET_SIZE_MIN = 56;
const PET_SIZE_MAX = 132;
const PET_SIZE_STEP = 2;

export async function renderSettingsPage() {
  $("page-title").textContent = "设置";
  $("date-label").textContent = "AI 生成为可选功能";
  const root = $("view-settings");
  clear(root);

  const prefs = await api.desktopPrefs().catch(() => ({ pet_enabled: true, pet_size: PET_SIZE_DEFAULT }));
  const petCard = el("section", { className: "settings-card" });
  petCard.append(el("h2", { text: "桌宠" }));
  const petEnabled = el("input", { type: "checkbox" });
  petEnabled.checked = prefs.pet_enabled !== false;
  petCard.append(el("label", { className: "check-row" }, [
    petEnabled,
    el("span", { text: "打开桌宠" }),
  ]));
  const savedSize = clampPetSize(prefs.pet_size);
  const sizeValue = el("span", { className: "pet-size-value", text: `${savedSize} px` });
  const sizeSlider = el("input", {
    type: "range",
    min: String(PET_SIZE_MIN),
    max: String(PET_SIZE_MAX),
    step: String(PET_SIZE_STEP),
  });
  sizeSlider.value = String(savedSize);
  petCard.append(el("div", { className: "field" }, [
    el("label", { text: "桌宠大小" }),
    el("div", { className: "pet-size-row" }, [sizeSlider, sizeValue]),
  ]));
  const recenterBtn = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "回到屏幕中间",
  });
  petCard.append(el("div", { className: "hero-actions" }, [recenterBtn]));
  await mountPetAppearance(petCard);
  petEnabled.addEventListener("change", async () => {
    const wanted = petEnabled.checked;
    try {
      const saved = await api.saveDesktopPrefs({ pet_enabled: wanted });
      petEnabled.checked = Boolean(saved.pet_enabled);
      const applied = await applyDesktopPetEnabled(Boolean(saved.pet_enabled));
      if (!applied) {
        showToast("当前窗口无法操作桌宠");
        return;
      }
      showToast(saved.pet_enabled ? "已打开桌宠" : "已关闭桌宠");
    } catch (error) {
      petEnabled.checked = !wanted;
      showToast(error.message || "保存失败");
    }
  });
  recenterBtn.addEventListener("click", async () => {
    const method = await resolveDesktopPetMethod("recenter_pet");
    if (!method) {
      showToast("仅桌面端可用");
      return;
    }
    try {
      const result = await method();
      if (result && result.ok) {
        showToast("桌宠已回到屏幕中间");
        return;
      }
      showToast("请先打开桌宠");
    } catch (error) {
      showToast(error.message || "回到屏幕中间失败");
    }
  });
  let currentSize = savedSize;
  sizeSlider.addEventListener("input", () => {
    sizeValue.textContent = `${clampPetSize(Number(sizeSlider.value))} px`;
  });
  sizeSlider.addEventListener("change", async () => {
    const wanted = clampPetSize(Number(sizeSlider.value));
    sizeSlider.value = String(wanted);
    sizeValue.textContent = `${wanted} px`;
    try {
      const saved = await api.saveDesktopPrefs({ pet_size: wanted });
      currentSize = clampPetSize(saved.pet_size);
      sizeSlider.value = String(currentSize);
      sizeValue.textContent = `${currentSize} px`;
      const applied = await applyDesktopPetSize(currentSize);
      if (!applied) {
        showToast("当前窗口无法操作桌宠");
        return;
      }
      showToast("桌宠大小已保存");
    } catch (error) {
      sizeSlider.value = String(currentSize);
      sizeValue.textContent = `${currentSize} px`;
      showToast(error.message || "保存失败");
    }
  });
  root.append(petCard);

  const current = await api.settings();
  const card = el("section", { className: "settings-card" });
  card.append(el("h2", { text: "智能录入与周报" }));
  card.append(el("p", {
    className: "muted",
    text: "不配置也可以手动管理清单。选一种生成方式后，智能录入和 AI 周报才可用。",
  }));

  const sourceApi = el("input", { type: "radio", name: "ai-source", value: "api" });
  const sourceAgent = el("input", { type: "radio", name: "ai-source", value: "agent" });
  sourceApi.checked = current.ai_source !== "agent";
  sourceAgent.checked = current.ai_source === "agent";
  card.append(el("div", { className: "source-row" }, [
    el("label", { className: "check-row" }, [sourceApi, el("span", { text: "API 密钥" })]),
    el("label", { className: "check-row" }, [sourceAgent, el("span", { text: "本机 Agent（不用填密钥）" })]),
  ]));
  const privacy = el("p", { className: "muted" });
  card.append(privacy);
  const apiBox = el("div", { className: "ai-source-box" });
  const agentBox = el("div", { className: "ai-source-box" });
  card.append(apiBox, agentBox);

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

  apiBox.append(field("接口地址", url));
  apiBox.append(field("API Key", key));
  apiBox.append(field("模型名", model));
  const visionRow = el("label", { className: "check-row" }, [vision, el("span", { text: "该模型支持图片输入" })]);
  apiBox.append(visionRow);
  apiBox.append(el("div", { className: "preset-row" }, [
    presetButton("OpenAI", "https://api.openai.com/v1", url),
    presetButton("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", url),
    presetButton("本地 Ollama", "http://localhost:11434/v1", url),
  ]));

  const agentSelect = el("select");
  const agentModel = el("select");
  const agentEffort = el("select");
  const agentNote = el("p", { className: "muted" });
  agentBox.append(field("Agent", agentSelect));
  agentBox.append(field("模型", agentModel));
  agentBox.append(field("思考强度", agentEffort));
  agentBox.append(agentNote);
  const agentState = { loaded: false, agents: [], savedId: current.ai_agent_id || "" };

  const status = el("p", { className: "muted", text: aiStatusText(current) });
  card.append(status);

  function currentSource() {
    return sourceAgent.checked ? "agent" : "api";
  }

  function refreshSourceUi() {
    const agentMode = currentSource() === "agent";
    apiBox.classList.toggle("hidden", agentMode);
    agentBox.classList.toggle("hidden", !agentMode);
    privacy.textContent = agentMode
      ? "Agent 只负责整理文字，结果要你确认后才写入清单。但它按平时的权限运行，可能读写文件、执行命令，请只把你信任的内容交给它。文字、图片和文档正文会发给该 Agent 背后的模型服务，Agent 可能在本机留下会话记录，不在今日清单的加密库里。"
      : "智能录入会把文字、图片、文档正文和已有项目名发给你填写的服务商，周报会发送选中的任务和提交。";
    if (agentMode && !agentState.loaded) loadAgents();
  }

  function fillOptions(select, items, followText, wanted) {
    select.replaceChildren(el("option", { value: "", text: followText }));
    for (const item of items) select.append(el("option", { value: item.id, text: item.name || item.id }));
    select.value = items.some((item) => item.id === wanted) ? wanted : "";
  }

  async function loadAgentOptions(agentId, wantedModel, wantedEffort) {
    fillOptions(agentModel, [], "跟随 Agent 默认", "");
    fillOptions(agentEffort, [], "跟随 Agent 默认", "");
    if (!agentId) return;
    try {
      const options = await api.aiAgentOptions(agentId);
      fillOptions(agentModel, options.models || [], "跟随 Agent 默认", wantedModel);
      fillOptions(agentEffort, options.efforts || [], "跟随 Agent 默认", wantedEffort);
    } catch (error) {
      showToast(error.message || "读取模型列表失败");
    }
  }

  function describeAgent() {
    const item = agentState.agents.find((entry) => entry.id === agentSelect.value);
    agentNote.textContent = item ? "能否读懂截图取决于这个 Agent 自己，读不到时会提示失败，原文会保留。" : "";
  }

  async function loadAgents() {
    agentNote.textContent = "正在检测本机 Agent…";
    try {
      const listed = await api.aiAgents();
      agentState.agents = listed.agents || [];
      agentState.loaded = true;
      agentSelect.replaceChildren();
      agentSelect.append(el("option", { value: "", text: "请选择" }));
      for (const item of agentState.agents) {
        const suffix = item.usable ? "" : `（${item.note || "不可用"}）`;
        const option = el("option", { value: item.id, text: `${item.name}${suffix}` });
        option.disabled = !item.usable;
        agentSelect.append(option);
      }
      const usable = agentState.agents.some((item) => item.id === agentState.savedId && item.usable);
      agentSelect.value = usable ? agentState.savedId : (listed.default_agent_id || "");
      const sameAsSaved = agentSelect.value === agentState.savedId;
      await loadAgentOptions(
        agentSelect.value,
        sameAsSaved ? current.ai_agent_model : "",
        sameAsSaved ? current.ai_agent_effort : "",
      );
      describeAgent();
      if (!agentState.agents.some((item) => item.usable)) {
        agentNote.textContent = "没有检测到可用的 Agent。请先安装并登录一个，例如 Claude Code、Codex、Cursor Agent。";
      }
    } catch (error) {
      agentNote.textContent = error.message || "检测失败";
    }
  }

  agentSelect.addEventListener("change", async () => {
    await loadAgentOptions(agentSelect.value, "", "");
    describeAgent();
  });
  sourceApi.addEventListener("change", refreshSourceUi);
  sourceAgent.addEventListener("change", refreshSourceUi);
  refreshSourceUi();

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
        payload.ai_source = currentSource();
        if (payload.ai_source === "agent") {
          if (!agentSelect.value) {
            showToast("请先选择一个可用的 Agent");
            return;
          }
          payload.ai_agent_id = agentSelect.value;
          payload.ai_agent_model = agentModel.value;
          payload.ai_agent_effort = agentEffort.value;
        }
        try {
          const saved = await api.saveSettings(payload);
          key.value = "";
          key.placeholder = saved.llm_key_set ? "已保存，留空则保持不变" : "API Key";
          agentState.savedId = saved.ai_agent_id || "";
          status.textContent = aiStatusText(saved);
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
      text: "清除 API 配置",
      onClick: async () => {
        try {
          await api.saveSettings({
            llm_base_url: "",
            llm_api_key: "",
            llm_model: "",
            llm_supports_vision: false,
          });
          await renderSettingsPage();
          showToast("已清除 API 配置");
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

function aiStatusText(settings) {
  if (settings.ai_ready) return `当前由 ${settings.ai_label} 生成，可以使用智能录入和 AI 周报。`;
  if (settings.ai_source === "agent") return `当前选了本机 Agent，但暂时不能用：${settings.ai_note || "请重新选择"}`;
  return "当前未配置，智能录入和 AI 周报不可用。";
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

function clampPetSize(value) {
  const size = Number(value);
  if (!Number.isFinite(size)) return PET_SIZE_DEFAULT;
  const stepped = Math.round(size / PET_SIZE_STEP) * PET_SIZE_STEP;
  return Math.min(PET_SIZE_MAX, Math.max(PET_SIZE_MIN, stepped));
}

function desktopPetMethod(name) {
  const method = window.pywebview && window.pywebview.api && window.pywebview.api[name];
  return typeof method === "function" ? method : null;
}

async function resolveDesktopPetMethod(name) {
  const ready = desktopPetMethod(name);
  if (ready) return ready;
  if (!window.pywebview) return null;
  await new Promise((resolve) => {
    if (desktopPetMethod(name)) {
      resolve();
      return;
    }
    const timer = window.setTimeout(resolve, 3000);
    window.addEventListener("pywebviewready", () => {
      window.clearTimeout(timer);
      resolve();
    }, { once: true });
  });
  return desktopPetMethod(name);
}

async function applyDesktopPetEnabled(enabled) {
  const setter = await resolveDesktopPetMethod("set_pet_enabled");
  if (!setter) return false;
  await setter(enabled);
  return true;
}

async function applyDesktopPetSize(size) {
  const setter = await resolveDesktopPetMethod("set_pet_size");
  if (!setter) return false;
  await setter(size);
  return true;
}
