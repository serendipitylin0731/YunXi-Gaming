"use strict";

(() => {
  const card = document.querySelector(".assessment-card");
  const text = card.querySelector(".assessment-text");
  const expand = card.querySelector("[data-open-dialog=notice-reader]");
  const reader = document.querySelector("#notice-reader .form-dialog-body");
  const overflows = () => text.scrollHeight > text.clientHeight + 1;

  // Keep the usual notice on one screen without making unusually long posts unreadable.
  function fitNotice() {
    card.classList.remove("compact", "overflowing");
    expand.hidden = true;
    if (overflows()) card.classList.add("compact");
    if (overflows()) {
      card.classList.add("overflowing");
      expand.hidden = false;
    }
  }

  expand.addEventListener("click", () => {
    const body = text.querySelector(".markdown-body");
    if (body) reader.replaceChildren(body.cloneNode(true));
  });
  new ResizeObserver(fitNotice).observe(document.querySelector("main"));
  document.fonts.ready.then(fitNotice);
  for (const img of card.querySelectorAll("img")) img.addEventListener("load", fitNotice);
})();
