"use strict";

(() => {
  const tabs = document.querySelectorAll(".announcement-tabs a");
  const publish = document.querySelector(".announcement-bar [data-open-dialog]");
  for (const tab of tabs) {
    tab.addEventListener("click", (event) => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (tab.getAttribute("aria-current") === "page") return;
      for (const link of tabs) {
        const selected = link === tab;
        link.setAttribute("aria-current", selected ? "page" : "false");
        const panel = document.getElementById(link.getAttribute("aria-controls"));
        panel.hidden = !selected;
        if (selected && publish) {
          const editor = panel.querySelector(".form-dialog");
          publish.dataset.openDialog = editor.id;
          publish.setAttribute("aria-controls", editor.id);
          publish.setAttribute("aria-expanded", String(!editor.hidden));
        }
      }
      history.replaceState(history.state, "", tab.href);
    });
  }
})();
