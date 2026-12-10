(() => {
  const storageKey = "yunxi.theme";
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  const choice = (value) =>
    value === "light" || value === "dark" ? value : "system";
  let preference = "system";
  let control;

  try {
    preference = choice(window.localStorage.getItem(storageKey));
  } catch {
    // A private or embedded browser can block access to local storage.
  }

  function applyTheme() {
    const theme =
      preference === "system"
        ? system.matches
          ? "dark"
          : "light"
        : preference;
    document.documentElement.dataset.theme = theme;
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute("content", theme === "dark" ? "#192436" : "#f8fafc");
    if (control) {
      control.value = preference;
      control.title = "显示主题 · " + control.selectedOptions[0].textContent;
    }
  }

  applyTheme();
  system.addEventListener("change", applyTheme);
  window.addEventListener("storage", (event) => {
    if (event.key !== storageKey && event.key !== null) return;
    preference = choice(event.newValue);
    applyTheme();
  });

  document.addEventListener("DOMContentLoaded", () => {
    control = document.getElementById("theme-choice");
    if (!control) return;
    applyTheme();
    control.closest(".theme-control").hidden = false;
    control.addEventListener("change", () => {
      preference = choice(control.value);
      applyTheme();
      try {
        window.localStorage.setItem(storageKey, preference);
      } catch {
        // The current page still applies the selection.
      }
    });
  });
})();
