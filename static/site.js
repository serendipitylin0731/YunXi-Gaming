"use strict";

const byId = (id) => document.getElementById(id);
const reducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)",
).matches;

function randomIndex(length) {
  const space = 2 ** 32;
  const limit = space - (space % length);
  const sample = new Uint32Array(1);
  do {
    crypto.getRandomValues(sample);
  } while (sample[0] >= limit);
  return sample[0] % length;
}

for (const form of document.querySelectorAll("[data-confirm]")) {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
}

function toggleFields(node, enabled) {
  node.hidden = !enabled;
  for (const field of node.querySelectorAll("input,textarea,select,button"))
    field.disabled = !enabled;
}
if (byId("kind")) {
  const syncKind = () => {
    for (const container of document.querySelectorAll("[data-kind]")) {
      toggleFields(container, container.dataset.kind === byId("kind").value);
    }
  };
  const syncPool = () =>
    toggleFields(byId("choose-pool"), byId("pool-mode").value === "custom");
  byId("kind").addEventListener("change", syncKind);
  byId("pool-mode").addEventListener("change", syncPool);
  syncKind();
  syncPool();
}
for (const btn of document.querySelectorAll(".random-map")) {
  btn.addEventListener("click", () => {
    const select = btn.form.elements.map;
    const options = Array.from(select.options).filter((option) => option.value);
    if (options.length) {
      select.value = options[randomIndex(options.length)].value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
}

if (byId("map-wheel")) {
  const cards = Array.from(document.querySelectorAll(".catalog .map-card"));
  const wheel = new TrackWheel(byId("map-wheel"), byId("open-map-wheel"));
  const repeat = byId("repeat");
  const used = new Set();
  const controls = [
    ...document.querySelectorAll("#map-filters input, #map-filters select"),
    repeat,
    byId("selected-only"),
    byId("reset-wheel"),
    byId("open-map-wheel"),
    byId("mark-maps"),
    byId("invert-maps"),
  ];
  let pool = [];
  let busy = false;
  function refresh(redraw = true) {
    pool = [];
    let shown = 0;
    const matches = trackFilter("map");
    for (const card of cards) {
      const d = card.dataset;
      card.hidden = !matches(d);
      if (!card.hidden) {
        shown++;
        if (
          (!byId("selected-only").checked ||
            card.querySelector("input").checked) &&
          (repeat.checked || !used.has(d.name))
        )
          pool.push(d.name);
      }
    }
    byId("mark-maps").disabled = busy || !shown;
    byId("invert-maps").disabled = busy || !shown;
    byId("shown-count").textContent = shown + " 张";
    byId("map-empty").hidden = shown !== 0;
    byId("pool-count").textContent = "当前可抽 " + pool.length + " 张赛道";
    byId("spin").disabled = busy || !pool.length;
    if (redraw) wheel.update(pool);
  }
  for (const ctrl of controls.filter((e) => e.matches("input, select"))) {
    ctrl.addEventListener("input", () => refresh());
  }
  for (const button of [byId("mark-maps"), byId("invert-maps")]) {
    button.addEventListener("click", () => {
      for (const card of cards) {
        if (card.hidden) continue;
        const input = card.querySelector("input");
        input.checked = button.id === "mark-maps" || !input.checked;
      }
      byId("selected-only").checked = true;
      refresh();
    });
  }
  for (const card of cards) card.addEventListener("change", () => refresh());
  byId("spin").addEventListener("click", async () => {
    if (busy || !pool.length) return;
    busy = true;
    byId("spin").disabled = true;
    for (const ctrl of controls) ctrl.disabled = true;
    for (const card of cards) card.querySelector("input").disabled = true;
    const winner = pool[randomIndex(pool.length)];
    byId("spin-result").textContent = "转盘抽取中…";
    // A completed spin remains on display until the next draw or filter change.
    if (wheel.names.length !== pool.length) wheel.update(pool);
    await wheel.land(winner, !reducedMotion);
    used.add(winner);
    byId("spin-result").textContent = "抽中赛道 · " + winner;
    busy = false;
    for (const ctrl of controls) ctrl.disabled = false;
    for (const card of cards) card.querySelector("input").disabled = false;
    refresh(false);
  });
  byId("reset-wheel").addEventListener("click", () => {
    used.clear();
    byId("spin-result").textContent = "等待抽取";
    refresh();
  });
  refresh();
}

const weeklyCanvas = byId("weekly-wheel");
if (weeklyCanvas) {
  const wheel = new TrackWheel(weeklyCanvas, byId("open-weekly-wheel"));
  const names = JSON.parse(byId("weekly-tracks").textContent);
  wheel.update(names);
  const zoom = byId("open-weekly-wheel");
  zoom.disabled = true;
  wheel
    .land(
      weeklyCanvas.dataset.winner,
      !reducedMotion && weeklyCanvas.hasAttribute("data-animate"),
    )
    .finally(() => {
      zoom.disabled = false;
    });
}

const voteDeadline = document.querySelector("[data-vote-reload-ms]");
if (voteDeadline) {
  const deadline = Date.now() + Number(voteDeadline.dataset.voteReloadMs);
  function checkVoteDeadline() {
    const remaining = deadline - Date.now();
    if (remaining <= 0) window.location.reload();
    else
      window.setTimeout(
        checkVoteDeadline,
        Math.min(remaining, 24 * 60 * 60 * 1000),
      );
  }
  checkVoteDeadline();
}
