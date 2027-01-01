"use strict";

(() => {
  const field = document.querySelector(".poster-field");
  const input = field.querySelector("input[type=file]");
  const remove = field.querySelector("[name=remove_photo]");
  const preview = field.querySelector("img");
  const original = preview.getAttribute("src");
  let selectedURL;
  const error = field.querySelector("[role=alert]");
  const clear = field.querySelector("[data-clear-poster]");

  function validate(message) {
    input.setCustomValidity(message);
    error.textContent = message;
    error.hidden = !message;
  }

  function showPoster(src) {
    preview.hidden = !src;
    if (src) preview.src = src;
    else preview.removeAttribute("src");
  }

  input.addEventListener("change", async () => {
    if (selectedURL) URL.revokeObjectURL(selectedURL);
    const file = input.files[0];
    clear.hidden = !file;
    if (remove) {
      remove.checked = false;
      remove.closest("label").hidden = !!file;
    }
    validate("");
    showPoster(original);
    if (!file) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      return validate("请选择 JPG、PNG 或 WebP 图片。");
    }
    if (file.size >= 10 * 1024 * 1024) return validate("请上传小于 10 MB 的图片。");
    const url = URL.createObjectURL(file);
    selectedURL = url;
    const image = new Image();
    image.src = url;
    input.setCustomValidity("正在读取海报，请稍候。");
    try {
      await image.decode();
      if (input.files[0] !== file) return;
      if (image.naturalHeight <= image.naturalWidth) {
        return validate("请上传竖版海报，图片高度应大于宽度。");
      }
      if (image.naturalWidth * image.naturalHeight > 24000000) {
        return validate("图片不能超过 2400 万像素。");
      }
      showPoster(url);
      validate("");
    } catch {
      if (input.files[0] === file) validate("图片无法读取，请重新选择。");
    }
  });
  remove?.addEventListener("change", () => showPoster(remove.checked ? null : original));
  clear.addEventListener("click", () => {
    input.value = "";
    input.dispatchEvent(new Event("change"));
    input.focus();
  });
})();
