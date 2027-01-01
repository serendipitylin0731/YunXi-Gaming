"use strict";

for (const form of document.querySelectorAll(".announcement-form")) {
  const body = form.elements.body;
  const toolbar = form.querySelector(".editor-toolbar");
  const count = form.querySelector(".editor-caption span");
  const preview = form.querySelector(".markdown-preview");
  const button = form.querySelector("[aria-controls]");
  toolbar.hidden = count.hidden = button.hidden = false;
  function updateCount() {
    count.textContent = body.value.length + " / " + body.maxLength;
    count.classList.toggle("near-limit", body.value.length >= body.maxLength * .95);
  }
  updateCount();
  body.addEventListener("input", updateCount);

  function format(mark) {
    const text = body.value;
    let start = body.selectionStart;
    let end = body.selectionEnd;
    let next, inset = 0;
    if (mark === "**") {
      // Keep the words selected, so pressing Bold a second time undoes it.
      if (start >= 2 && text.slice(start - 2, start) === mark && text.slice(end, end + 2) === mark) {
        next = text.slice(start, end);
        start -= mark.length;
        end += mark.length;
      } else {
        next = mark + (text.slice(start, end) || "重点") + mark;
        inset = mark.length;
      }
    } else {
      start = text.slice(0, start).lastIndexOf("\n") + 1;
      if (end > start && text[end - 1] === "\n") end--;
      const boundary = text.indexOf("\n", end);
      end = boundary < 0 ? text.length : boundary;
      const lines = text.slice(start, end).split("\n");
      const remove = lines.every((line) => line.startsWith(mark));
      next = lines.map((line) => remove ? line.slice(mark.length)
        : mark + line.replace(/^(?:## |- |> )/, "")).join("\n");
    }
    body.focus({ preventScroll: true });
    if (text.length - (end - start) + next.length > body.maxLength) {
      count.textContent = "排版后将超过 " + body.maxLength + " 字";
      count.classList.add("near-limit");
      return;
    }
    const scroll = body.scrollTop;
    body.setRangeText(next, start, end, "select");
    body.setSelectionRange(start + (next === mark ? mark.length : inset), start + next.length - inset);
    body.scrollTop = scroll;
    updateCount();
  }

  toolbar.addEventListener("click", (event) => {
    const control = event.target.closest("[data-format]");
    if (control) format(control.dataset.format);
  });
  body.addEventListener("keydown", (event) => {
    if (!event.isComposing && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "b") {
      event.preventDefault();
      format("**");
    }
  });

  let request;
  function showEditor() {
    request?.abort();
    button.textContent = "预览正文";
    button.setAttribute("aria-expanded", "false");
    preview.replaceChildren();
    preview.hidden = true;
    toolbar.hidden = body.hidden = false;
    body.focus({ preventScroll: true });
  }

  button.addEventListener("click", async () => {
    if (!preview.hidden) {
      showEditor();
      return;
    }
    const draft = body.value;
    preview.style.height = toolbar.offsetHeight + body.offsetHeight + "px";
    toolbar.hidden = body.hidden = true;
    preview.hidden = false;
    preview.scrollTop = 0;
    button.textContent = "返回编辑";
    button.setAttribute("aria-expanded", "true");
    preview.scrollIntoView({ block: "nearest" });
    if (!draft.trim()) {
      preview.textContent = "正文为空。";
      return;
    }
    preview.textContent = "正在生成预览…";
    request = new AbortController();
    const { signal } = request;
    try {
      const response = await fetch(form.dataset.previewUrl, {
        method: "POST",
        body: new URLSearchParams({_csrf: form.elements._csrf.value, body: draft}),
        signal,
      });
      if (!response.ok) throw new Error("Preview request failed");
      const rendered = await response.json();
      if (!signal.aborted && body.value === draft) preview.innerHTML = rendered.html;
    } catch {
      if (!signal.aborted) preview.textContent = "暂时无法预览，请重试。";
    }
  });
}

for (const field of document.querySelectorAll(".poster-field")) {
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
    input.setCustomValidity("正在读取图片，请稍候。");
    try {
      await image.decode();
      if (input.files[0] !== file) return;
      if (field.hasAttribute("data-portrait") && image.naturalHeight <= image.naturalWidth) {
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
}
