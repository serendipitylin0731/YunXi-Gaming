"use strict";

(() => {
  const catalog = document.querySelector(".catalog");
  if (!catalog) return;
  const cards = Array.from(catalog.querySelectorAll(".map-card"));
  const tracks = new Map(cards.map((card) => [card.dataset.id, {
    name: card.dataset.name,
    image: card.querySelector("img").getAttribute("src"),
    stars: Number(card.dataset.stars),
  }]));
  const poolButton = byId("map-reel-pool");
  const reel = new TrackReel(byId("map-reel"), poolButton);
  const repeat = byId("repeat");
  const spinButton = byId("spin");
  const result = byId("spin-result");
  const selectedOnly = byId("selected-only");
  const filtered = byId("filtered-pool");
  const used = new Set();
  const filters = bindTrackFilters("map", () => refresh());
  const mark = byId("mark-maps");
  const invert = byId("invert-maps");
  const clear = byId("clear-maps");
  const controls = [
    ...document.querySelectorAll(".draw-settings input, .draw-settings button"),
    byId("reset-reel"), poolButton, mark, invert, clear,
    ...document.querySelectorAll('[data-open-dialog="track-manager"]'),
  ];
  let pool;
  let busy = false;

  function refresh({ keepPreview = false, force = false } = {}) {
    const { matches, summary } = filters.read();
    const shown = [];
    const checked = [];
    let checkedInView = 0;
    for (const card of cards) {
      const track = tracks.get(card.dataset.id);
      card.hidden = !matches(card.dataset);
      if (!card.hidden) shown.push(track);
      if (card.querySelector("input").checked) {
        checked.push(track);
        if (!card.hidden) checkedInView++;
      }
    }
    // Filters narrow the list. A hand-picked pool can span several searches.
    if (!checked.length) filtered.checked = true;
    selectedOnly.disabled = busy || !checked.length;
    const source = selectedOnly.checked ? checked : shown;
    const nextPool = source.filter((track) => repeat.checked || !used.has(track.name));
    const changed = !pool || nextPool.length !== pool.length || nextPool.some((track, i) => track !== pool[i]);
    pool = nextPool;
    mark.disabled = invert.disabled = busy || !shown.length;
    mark.textContent = shown.length && shown.length === checkedInView ? "取消全选" : "全选结果";
    clear.disabled = busy || !checked.length;
    byId("filtered-total").textContent = shown.length;
    byId("checked-total").textContent = checked.length;
    byId("map-filter-count").textContent = `找到 ${shown.length} 张`;
    const outside = checked.length - checkedInView;
    byId("shown-count").textContent = `${shown.length} 张` + (checked.length ? ` · 已勾选 ${checked.length} 张` : "");
    byId("checked-total").parentElement.title = outside ? `包含筛选结果以外的 ${outside} 张赛道` : "从所有勾选的赛道中抽取";
    byId("map-summary").textContent = [summary, outside && `另有 ${outside} 张已勾选赛道未显示`]
      .filter(Boolean).join(" · ");
    byId("map-empty").hidden = shown.length !== 0;

    let hint = (selectedOnly.checked ? "已勾选" : "筛选结果") + ` · 可抽 ${pool.length} 张`;
    if (!source.length) hint = "暂无匹配赛道，请调整筛选";
    else if (!pool.length) hint = "已抽完，请重置记录";
    byId("pool-count").textContent = hint;
    spinButton.disabled = busy || !pool.length;
    if (changed || force) {
      reel.update(pool, keepPreview);
      if (!keepPreview) drawStatus(result, "");
    }
  }

  for (const ctrl of [repeat, selectedOnly, filtered]) {
    ctrl.addEventListener("change", () => refresh());
  }
  for (const button of [mark, invert, clear]) {
    button.addEventListener("click", () => {
      const visible = cards.filter((card) => !card.hidden);
      const markAll = visible.some((card) => !card.querySelector("input").checked);
      for (const card of button === clear ? cards : visible) {
        const input = card.querySelector("input");
        input.checked = button === invert ? !input.checked : button === mark && markAll;
      }
      selectedOnly.checked = true;
      refresh();
    });
  }
  catalog.addEventListener("change", (event) => {
    if (!event.target.matches(".map-check input")) return;
    selectedOnly.checked = true;
    refresh();
  });
  catalog.querySelector("[data-show-all]").addEventListener("click", () => {
    filters.clear();
    refresh();
  });
  async function spin() {
    if (busy || !pool.length) return;
    busy = true;
    const focused = document.activeElement;
    spinButton.disabled = true;
    for (const ctrl of controls) ctrl.disabled = true;
    for (const card of cards) card.querySelector("input").disabled = true;
    const { name, stars } = pool[randomIndex(pool.length)];
    drawStatus(result, "正在抽图…");
    try {
      await reel.spin(name, !reducedMotion);
      used.add(name);
      drawStatus(result, `${name}，${stars} 星`);
    } catch {
      drawStatus(result, "未能完成抽图，请重试。", true);
    } finally {
      busy = false;
      for (const ctrl of controls) ctrl.disabled = false;
      for (const card of cards) card.querySelector("input").disabled = false;
      refresh({ keepPreview: true });
      if (focused === spinButton && !focused.disabled && document.activeElement === document.body)
        focused.focus({ preventScroll: true });
    }
  }
  spinButton.addEventListener("click", spin);
  byId("reset-reel").addEventListener("click", () => {
    used.clear();
    refresh({ force: true });
  });
  refresh();
  const manager = byId("track-manager");
  if (!manager) return;

  const form = byId("edit-track");
  const selector = form.elements.map;
  const details = form.querySelector(".track-details");
  const save = form.querySelector('[type="submit"]');
  const feedback = byId("track-tag-feedback");
  const bulk = byId("bulk-track-tags");
  const tabs = manager.querySelectorAll(".manager-switch button");
  let feedbackTimer;

  function showPanel(id) {
    for (const tab of tabs) {
      const panel = byId(tab.getAttribute("aria-controls"));
      panel.hidden = panel.id !== id;
      tab.setAttribute("aria-pressed", String(!panel.hidden));
    }
  }
  for (const tab of tabs) {
    tab.addEventListener("click", () => showPanel(tab.getAttribute("aria-controls")));
  }

  function loadTagMembers() {
    const tag = bulk.elements.tag.value;
    const members = cards.filter((card) => card.dataset.tag.split(",").includes(tag));
    bulk.elements.original_members.value = members.map((card) => Number(card.dataset.id))
      .sort((a, b) => a - b).join(",");
    bulk.elements.names.value = members.map((card) => card.dataset.name).join("\n");
    bulk.querySelector('[role="alert"]').hidden = true;
    bulk.elements.names.dispatchEvent(new Event("input", { bubbles: true }));
  }
  bulk.elements.tag.addEventListener("change", loadTagMembers);

  function prefill() {
    const track = byId("map-" + selector.value)?.dataset;
    details.disabled = save.disabled = !track;
    byId("track-error").hidden = true;
    if (!track) return;
    form.elements.stars.value = form.elements.original_stars.value = track.stars;
    form.elements.release_date.value = form.elements.original_release_date.value = track.releaseDate;
    form.elements.original_tags.value = track.tag;
    const labels = track.tag.split(",");
    for (const input of details.querySelectorAll('[name="tags"]')) input.checked = labels.includes(input.value);
  }
  selector.addEventListener("change", prefill);
  document.querySelector('[data-open-dialog="track-manager"]').addEventListener("click", () => {
    showPanel(form.id);
    const visible = cards.filter((card) => !card.hidden);
    const checked = visible.filter((card) => card.querySelector("input").checked);
    const candidate = visible.length === 1 ? visible[0] : checked.length === 1 ? checked[0] : null;
    selector.value = candidate?.dataset.id || "";
    selector.dispatchEvent(new Event("change", { bubbles: true }));
    loadTagMembers();
  });

  function updateTags(card, tag) {
    card.dataset.tag = tag;
    const chips = (tag ? tag.split(",") : []).map((label) => {
      const chip = document.createElement("span");
      chip.className = "map-tag";
      chip.dataset.tag = label;
      chip.textContent = label;
      return chip;
    });
    card.querySelector("[data-track-tags]").replaceChildren(...chips);
  }
  // Reuse the server's ordering, including same-day release ties, in both grids.
  function updateCard(card, { tag, stars, release_date, next_id }) {
    const grid = card.parentElement;
    const next = grid.querySelector(`.map-card[data-id="${next_id}"]`);
    if (card.nextElementSibling !== next) grid.insertBefore(card, next);
    updateTags(card, tag);
    Object.assign(card.dataset, { stars, releaseDate: release_date || "" });
    card.querySelector(".map-stars").textContent = stars + " 星";
    card.querySelector(".map-date")?.remove();
    if (release_date) {
      const line = document.createElement("small");
      line.className = "map-date";
      const time = document.createElement("time");
      time.dateTime = time.textContent = release_date;
      line.append(time, " 上线");
      card.querySelector(".map-caption").append(line);
    }
  }

  manager.addEventListener("cancel", (event) => {
    if (manager.hasAttribute("aria-busy")) event.preventDefault();
  });
  // The shared confirmation handler runs first for bulk replacements.
  document.addEventListener("submit", async (event) => {
    const target = event.target;
    if (event.defaultPrevented || (target !== form && target !== bulk)) return;
    event.preventDefault();
    if (manager.hasAttribute("aria-busy") || (target === form && save.disabled)) return;
    const data = new FormData(target);
    const id = selector.value;
    const position = window.scrollY;
    const message = target.querySelector('[role="alert"]');
    const inputs = manager.querySelectorAll("button:enabled, input:enabled, textarea:enabled, select:enabled");
    manager.setAttribute("aria-busy", "true");
    for (const input of inputs) input.disabled = true;
    message.hidden = true;
    try {
      const response = await fetch(target.getAttribute("action") || location.pathname, {
        method: "POST", headers: { Accept: "application/json" }, body: data, redirect: "error",
      });
      const result = await response.json();
      if (typeof result.tag === "string") {
        tracks.get(id).stars = result.stars;
        updateCard(byId("map-" + id), result);
        updateCard(document.querySelector(`#track-dialog .map-card[data-id="${id}"]`), result);
        selector.dispatchEvent(new Event("change", { bubbles: true }));
        refresh({ force: true });
      } else if (result.updated) {
        for (const [key, tag] of Object.entries(result.updated)) {
          for (const card of document.querySelectorAll(`.map-card[data-id="${key}"]`))
            updateTags(card, tag);
        }
        refresh();
      }
      if (response.ok) {
        manager.close();
        window.scrollTo({ top: position, behavior: "instant" });
        feedback.hidden = false;
        feedback.textContent = target === bulk ? "标签名单已保存" : tracks.get(id).name + " · 已保存";
        clearTimeout(feedbackTimer);
        feedbackTimer = setTimeout(() => { feedback.hidden = true; }, 3000);
      } else {
        message.textContent = result.error || "赛道资料未保存，请重试。";
        message.hidden = false;
      }
    } catch {
      message.textContent = "无法确认保存结果，请重试。";
      message.hidden = false;
    } finally {
      manager.removeAttribute("aria-busy");
      for (const input of inputs) input.disabled = false;
    }
  });
})();
