"use strict";

(() => {
  const form = document.getElementById("announcement-form");
  const body = form.elements.body;
  const toolbar = form.querySelector(".editor-toolbar");
  const count = document.getElementById("editor-count");
  const preview = document.getElementById("announcement-preview");
  const button = document.getElementById("preview-announcement");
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
})();
