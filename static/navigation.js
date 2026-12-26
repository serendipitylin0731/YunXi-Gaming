"use strict";

(() => {
  const preferenceKey = "yunxi.sidebar";
  const mobile = window.matchMedia("(max-width: 820px), (max-width: 980px) and (max-height: 540px)");
  const root = document.documentElement;
  let desktopCompact = false;
  let mobileOpen = false;
  try {
    desktopCompact = localStorage.getItem(preferenceKey) === "compact";
  } catch {
    // The sidebar also works when browser storage is unavailable.
  }

  function isCompact() {
    return mobile.matches ? !mobileOpen : desktopCompact;
  }
  function setWidth() {
    root.dataset.rail = isCompact() ? "compact" : "wide";
  }
  setWidth();
  root.classList.add("has-navigation");

  document.addEventListener("DOMContentLoaded", () => {
    const rail = document.getElementById("rail");
    const menu = document.getElementById("menu-button");
    const toggle = document.getElementById("rail-toggle");
    const shade = document.getElementById("scrim");
    const workspace = document.querySelector(".workspace");
    const skip = document.querySelector(".skip");
    const back = document.querySelector("[data-page-back]");

    back?.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const navigation = window.navigation;
      const current = navigation?.currentEntry;
      const previous = current && navigation.entries().findLast((entry) =>
        entry.index < current.index && new URL(entry.url).pathname !== location.pathname,
      );
      if (previous) {
        event.preventDefault();
        history.go(previous.index - current.index);
        return;
      }
      if (!document.referrer || history.length < 2) return;
      const referrer = new URL(document.referrer);
      if (referrer.origin === location.origin && referrer.pathname !== location.pathname) {
        event.preventDefault();
        history.back();
      }
    });

    if (!rail) return;

    function render() {
      setWidth();
      const compact = isCompact();
      const label = compact ? "展开侧栏" : "收起侧栏";
      toggle.setAttribute("aria-expanded", String(!compact));
      toggle.setAttribute("aria-label", label);
      toggle.title = label;
      toggle.querySelector("span").textContent = label;
      const overlay = mobile.matches && mobileOpen;
      menu.setAttribute("aria-expanded", String(overlay));
      shade.hidden = !overlay;
      workspace.inert = overlay;
      skip.inert = overlay;
    }
    toggle.hidden = false;
    menu.hidden = false;
    render();
    menu.addEventListener("click", () => {
      mobileOpen = true;
      render();
      (rail.querySelector("[aria-current]") || rail.querySelector("nav a")).focus();
    });
    toggle.addEventListener("click", () => {
      if (mobile.matches) return closeOverlay();
      desktopCompact = !desktopCompact;
      try {
        localStorage.setItem(
          preferenceKey,
          desktopCompact ? "compact" : "wide",
        );
      } catch {
        // Keep the current page's choice in memory.
      }
      render();
    });
    function closeOverlay() {
      mobileOpen = false;
      render();
      menu.focus({ preventScroll: true });
    }
    shade.addEventListener("click", closeOverlay);
    document.addEventListener("keydown", (event) => {
      if (mobileOpen && event.key === "Escape") closeOverlay();
    });
    mobile.addEventListener("change", () => {
      mobileOpen = false;
      render();
    });
    window.addEventListener("pageshow", (event) => {
      if (!event.persisted) return;
      mobileOpen = false;
      render();
    });
    window.addEventListener("storage", (event) => {
      if (event.key === preferenceKey || event.key === null) {
        desktopCompact = event.newValue === "compact";
        render();
      }
    });
  });
})();
