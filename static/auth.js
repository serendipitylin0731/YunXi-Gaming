"use strict";

(() => {
  const form = document.querySelector(".auth form");
  for (const toggle of document.querySelectorAll(".password-toggle")) {
    const password = document.getElementById(toggle.getAttribute("aria-controls"));
    function reveal(visible) {
      password.type = visible ? "text" : "password";
      toggle.title = visible ? "隐藏密码" : "显示密码";
      toggle.setAttribute("aria-label", toggle.title);
    }
    toggle.hidden = false;
    toggle.addEventListener("click", () => reveal(password.type === "password"));
    password.form.addEventListener("submit", () => reveal(false));
    window.addEventListener("pagehide", () => reveal(false));
  }

  const avatar = form?.elements.avatar;
  if (avatar) {
    // site.js handles file selection and preview. Keep the native input without JS.
    avatar.hidden = true;
    avatar.nextElementSibling.hidden = false;
  }

  const city = document.querySelector('input[name="city"]');
  if (city) {
    const limit = city.closest("label").dataset.limit;
    city.inputMode = "numeric";
    city.form.querySelector("[data-score-hint]").hidden = false;
    city.addEventListener("input", (event) => {
      if (event.isComposing) return;
      // Some numeric keyboards have no decimal point. Keep dotted input editable.
      if (!event.inputType?.startsWith("delete") && city.validity.patternMismatch) {
        city.value = city.value.replace(/^(\d)\.?(\d\d)\.?(\d\d)$/, "$1.$2.$3");
      }
      let error = "";
      if (city.validity.patternMismatch || city.value === "0.00.00") {
        error = "请填写有效成绩，例如 " + city.placeholder + "。";
      } else if (limit && city.value > limit) {
        error = "本次用时不得超过 " + limit + "。";
      }
      city.setCustomValidity(error);
    });
  }

  const uid = form?.elements.uid;
  uid?.addEventListener("input", () => {
    uid.setCustomValidity(uid.validity.patternMismatch ? "请输入 8 位数字 UID。" : "");
  });
})();
