"use strict";

// Reuse the article so opening a long announcement doesn't reload its images.
const expandNews = document.getElementById("expand-news");
if (expandNews) {
  const article = document.querySelector(".home-news-item");
  const reader = document.getElementById("news-reader");
  let position = 0;
  expandNews.hidden = false;
  expandNews.addEventListener("click", () => {
    position = article.scrollTop;
    reader.append(article);
    reader.showModal();
    article.scrollTop = position;
  });
  // Closed dialogs have no layout, so save the offset while the article is visible.
  article.addEventListener("scroll", () => {
    if (reader.open) position = article.scrollTop;
  });
  reader.addEventListener("close", () => {
    reader.before(article);
    article.scrollTop = position;
  });
}

// Keep complete rows at their natural height. Measure the slot including any
// existing action so showing/hiding it cannot change the next fit decision.
const rankSpace = document.querySelector(".rank-space");
if (rankSpace && "ResizeObserver" in window) {
  const table = rankSpace.querySelector("table");
  const action = document.getElementById("week-action");
  const panel = rankSpace.closest(".week-panel");
  const fitRanking = () => {
    if (!rankSpace.clientWidth) return;
    const size = parseFloat(getComputedStyle(panel).getPropertyValue("--action-size"));
    const available = rankSpace.clientHeight + (action && !action.hidden ? size : 0);
    const row = table?.tBodies[0].rows[0];
    const rowHeight = row?.getBoundingClientRect().height || 0;
    const heading = table?.tHead.getBoundingClientRect().height || 0;
    if (action) {
      const content = table ? heading + rowHeight * table.tBodies[0].rows.length : 58;
      action.hidden = content + size > available;
    }
    if (rowHeight) {
      const limit = Math.max(1, Math.floor((available - heading) / rowHeight));
      for (const tr of table.tBodies[0].rows) tr.hidden = tr.sectionRowIndex >= limit;
    }
  };
  const observer = new ResizeObserver(() => requestAnimationFrame(fitRanking));
  observer.observe(rankSpace);
  if (table) observer.observe(table.tBodies[0].rows[0]);
  fitRanking();
}

// Back/forward cache can restore the page without a request. Refresh only the
// artwork so returning to the dashboard preserves the selected tab and scroll.
window.addEventListener("pageshow", async (event) => {
  if (!event.persisted) return;
  try {
    const response = await fetch(location.pathname, { cache: "no-store" });
    if (!response.ok) return;
    const template = document.createElement("template");
    template.innerHTML = await response.text();
    const scene = template.content.querySelector(".home-scenery");
    if (scene) document.querySelector(".home-scenery").replaceWith(scene);
  } catch {
    // The restored banner is still usable offline.
  }
});
