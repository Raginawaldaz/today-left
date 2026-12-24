import { api } from "./api.js";
import { el, showToast } from "./ui.js";

const PET_STATES = [
  { key: "idle", label: "待机", required: true },
  { key: "happy", label: "开心", required: false },
  { key: "urgent", label: "着急", required: false },
  { key: "draft", label: "有草稿", required: false },
];
const BUILTIN_PREVIEW = {
  idle: "/static/pet/sheep_idle.png",
  happy: "/static/pet/sheep_happy.png",
  urgent: "/static/pet/sheep_urgent.png",
  draft: "/static/pet/sheep_draft.png",
};
const DEFAULT_NAME = "小羊";
const NAME_MAX_LEN = 8;
const OUTPUT_SIZE = 360;
const SOURCE_MAX_BYTES = 10 * 1024 * 1024;
const SOURCE_MAX_SIDE = 4096;
const ACCEPTED_TYPES = ["image/png", "image/webp"];
const ALPHA_OPAQUE = 255;
const ALPHA_VISIBLE = 0;

export async function mountPetAppearance(card) {
  const profile = await api.petProfile().catch(() => emptyProfile());
  const intro = el("p", {
    className: "muted",
    text: appearanceHint(profile.name),
  });
  card.append(intro);
  card.append(el("p", {
    className: "muted",
    text: "图片需要透明背景，会在本机明文保存，仅对 Windows 桌宠生效。登录前也要显示，所以不按账户分开。",
  }));

  const nameInput = el("input", {
    type: "text",
    maxlength: String(NAME_MAX_LEN),
    placeholder: DEFAULT_NAME,
  });
  nameInput.value = profile.name || DEFAULT_NAME;
  const nameRow = el("div", { className: "pet-name-row" }, [
    nameInput,
    el("button", {
      className: "btn btn-primary",
      type: "button",
      text: "保存名字",
      onClick: async () => {
        try {
          const saved = await api.savePetProfile({ name: nameInput.value });
          paint(saved);
          showToast("名字已保存");
        } catch (error) {
          showToast(error.message || "保存失败");
        }
      },
    }),
  ]);
  card.append(el("div", { className: "field" }, [
    el("label", { text: "桌宠名字" }),
    nameRow,
  ]));

  const slots = el("div", { className: "pet-slots" });
  const slotNodes = {};
  for (const state of PET_STATES) {
    const preview = el("img", { alt: "", className: "pet-slot-preview" });
    const note = el("p", { className: "muted pet-slot-note", text: "" });
    const fileInput = el("input", {
      type: "file",
      accept: "image/png,image/webp",
    });
    fileInput.classList.add("hidden");
    const uploadBtn = el("button", {
      className: "btn btn-ghost",
      type: "button",
      text: "上传",
      onClick: () => fileInput.click(),
    });
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files && fileInput.files[0];
      fileInput.value = "";
      if (!file) return;
      try {
        const png = await preparePetImage(file);
        const form = new FormData();
        form.append("image", png, `${state.key}.png`);
        const saved = await api.savePetProfileImage(state.key, form);
        paint(saved);
        showToast(`${state.label}图已保存`);
      } catch (error) {
        showToast(error.message || "上传失败");
      }
    });
    const slot = el("div", { className: "pet-slot" }, [
      el("strong", { text: state.required ? `${state.label}（必传）` : state.label }),
      preview,
      note,
      uploadBtn,
      fileInput,
    ]);
    slots.append(slot);
    slotNodes[state.key] = { preview, note, uploadBtn, fileInput };
  }
  card.append(slots);

  const resetBtn = el("button", {
    className: "btn btn-ghost",
    type: "button",
    text: "恢复默认小羊",
    onClick: async () => {
      if (!window.confirm("恢复默认小羊？自定义图片和名字都会清掉。")) return;
      try {
        const saved = await api.resetPetProfile();
        paint(saved);
        showToast("已恢复默认小羊");
      } catch (error) {
        showToast(error.message || "恢复失败");
      }
    },
  });
  card.append(el("div", { className: "hero-actions" }, [resetBtn]));

  function paint(next) {
    const name = next.name || DEFAULT_NAME;
    nameInput.value = name;
    intro.textContent = appearanceHint(name);
    const hasIdle = Boolean(next.images && next.images.idle);
    for (const state of PET_STATES) {
      const node = slotNodes[state.key];
      const custom = next.images ? next.images[state.key] : null;
      if (custom) {
        node.preview.src = custom;
        node.note.textContent = "已使用自定义图";
      } else if (hasIdle && state.key !== "idle") {
        node.preview.src = next.images.idle;
        node.note.textContent = "使用待机图";
      } else {
        node.preview.src = BUILTIN_PREVIEW[state.key];
        node.note.textContent = state.required ? "当前是默认小羊" : "未自定义时使用默认小羊";
      }
      const locked = state.key !== "idle" && !hasIdle;
      node.uploadBtn.disabled = locked;
      node.fileInput.disabled = locked;
    }
  }

  paint(profile);
  return profile;
}

function appearanceHint(name) {
  const petName = name || DEFAULT_NAME;
  return `打开后，桌面右下角会显示${petName}。关闭后${petName}不会出现，托盘里也不再提供显示或隐藏。`;
}

function emptyProfile() {
  return {
    name: DEFAULT_NAME,
    customized: false,
    images: { idle: null, happy: null, urgent: null, draft: null },
  };
}

async function preparePetImage(file) {
  if (!ACCEPTED_TYPES.includes(file.type)) {
    throw new Error("请上传 PNG 或 WebP 图片");
  }
  if (file.size > SOURCE_MAX_BYTES) {
    throw new Error("原图不能超过 10MB");
  }
  const image = await loadImage(file);
  if (image.width > SOURCE_MAX_SIDE || image.height > SOURCE_MAX_SIDE) {
    throw new Error("图片边长不能超过 4096");
  }
  const source = drawToCanvas(image, image.width, image.height);
  const pixels = source.getContext("2d").getImageData(0, 0, source.width, source.height);
  const bounds = contentBounds(pixels);
  if (!bounds.hasTransparent) {
    throw new Error("请使用透明背景的图片");
  }
  if (!bounds.hasVisible) {
    throw new Error("图片是全透明的");
  }
  const croppedWidth = bounds.right - bounds.left + 1;
  const croppedHeight = bounds.bottom - bounds.top + 1;
  const scale = Math.min(OUTPUT_SIZE / croppedWidth, OUTPUT_SIZE / croppedHeight);
  const drawWidth = Math.max(1, Math.round(croppedWidth * scale));
  const drawHeight = Math.max(1, Math.round(croppedHeight * scale));
  const output = document.createElement("canvas");
  output.width = OUTPUT_SIZE;
  output.height = OUTPUT_SIZE;
  const ctx = output.getContext("2d");
  ctx.clearRect(0, 0, OUTPUT_SIZE, OUTPUT_SIZE);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  const dx = Math.round((OUTPUT_SIZE - drawWidth) / 2);
  const dy = OUTPUT_SIZE - drawHeight;
  ctx.drawImage(
    source,
    bounds.left,
    bounds.top,
    croppedWidth,
    croppedHeight,
    dx,
    dy,
    drawWidth,
    drawHeight,
  );
  const blob = await canvasBlob(output);
  if (blob.size > 1024 * 1024) {
    throw new Error("处理后的图片仍超过 1MB，请换一张更简单的图");
  }
  return blob;
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      URL.revokeObjectURL(url);
      resolve(image);
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("无法读取这张图片"));
    };
    image.src = url;
  });
}

function drawToCanvas(image, width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, width, height);
  ctx.drawImage(image, 0, 0);
  return canvas;
}

function contentBounds(imageData) {
  const { data, width, height } = imageData;
  let left = width;
  let top = height;
  let right = -1;
  let bottom = -1;
  let hasTransparent = false;
  let hasVisible = false;
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const alpha = data[(y * width + x) * 4 + 3];
      if (alpha < ALPHA_OPAQUE) hasTransparent = true;
      if (alpha <= ALPHA_VISIBLE) continue;
      hasVisible = true;
      if (x < left) left = x;
      if (y < top) top = y;
      if (x > right) right = x;
      if (y > bottom) bottom = y;
    }
  }
  return { left, top, right, bottom, hasTransparent, hasVisible };
}

function canvasBlob(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (!blob) {
        reject(new Error("无法导出图片"));
        return;
      }
      resolve(blob);
    }, "image/png");
  });
}
