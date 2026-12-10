(() => {
  const form = document.getElementById("announcement-form");
  const body = form.elements.body;
  const preview = document.getElementById("announcement-preview");
  const button = document.getElementById("preview-announcement");
  button.hidden = false;
  body.addEventListener("input", () => { preview.hidden = true; });

  button.addEventListener("click", async () => {
    const draft = body.value;
    preview.hidden = false;
    if (!draft.trim()) {
      preview.textContent = "正文为空。";
      return;
    }
    preview.textContent = "正在生成预览…";
    button.disabled = true;
    try {
      const response = await fetch(form.dataset.previewUrl, {
        method: "POST",
        body: new URLSearchParams({_csrf: form.elements._csrf.value, body: draft}),
      });
      if (!response.ok) throw new Error("Preview request failed");
      const rendered = await response.json();
      if (body.value === draft) preview.innerHTML = rendered.html;
    } catch {
      preview.textContent = "暂时无法预览，请重试。";
    } finally {
      button.disabled = false;
    }
  });
})();
