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
      ?.setAttribute("content", theme === "dark" ? "#101e34" : "#fbfdff");
    if (control) {
      control.querySelector(`[value="${preference}"]`).checked = true;
    }
  }

  applyTheme();
  system.addEventListener("change", applyTheme);
  window.addEventListener("storage", (event) => {
    if (event.key !== storageKey && event.key !== null) return;
    preference = choice(event.newValue);
    applyTheme();
  });

  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    try {
      preference = choice(localStorage.getItem(storageKey));
    } catch { /* Keep the in-memory setting. */ }
    applyTheme();
  });

  document.addEventListener("DOMContentLoaded", () => {
    control = document.querySelector(".theme-control");
    if (!control) return;
    applyTheme();
    control.hidden = false;
    control.addEventListener("change", (event) => {
      preference = choice(event.target.value);
      // A full-page snapshot during a rail resize would crossfade two layouts.
      const resizing = document.querySelector(".workspace")?.getAnimations?.().length;
      if (!resizing && document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        document.startViewTransition(applyTheme);
      } else {
        applyTheme();
      }
      try {
        window.localStorage.setItem(storageKey, preference);
      } catch {
        // The current page still applies the selection.
      }
    });
  });
})();
