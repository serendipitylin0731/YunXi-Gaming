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

const rail = byId("rail");
const menu = document.querySelector(".mobile-toggle");
function toggleMenu(open) {
  rail.classList.toggle("open", open);
  menu.setAttribute("aria-expanded", String(open));
  byId("scrim").hidden = !open;
}
menu.addEventListener("click", () =>
  toggleMenu(!rail.classList.contains("open")),
);
byId("scrim").addEventListener("click", () => toggleMenu(false));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && rail.classList.contains("open")) {
    toggleMenu(false);
    menu.focus();
  }
});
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
  byId("race-tag").addEventListener("change", (event) => {
    if (event.target.value) {
      for (const box of document.querySelectorAll("[name=pool]")) {
        if (box.dataset.tag === event.target.value) box.checked = true;
      }
    }
    event.target.value = "";
  });
  syncKind();
  syncPool();
}
for (const btn of document.querySelectorAll(".random-map")) {
  btn.addEventListener("click", () => {
    const select = btn.form.elements.map;
    if (select.length) select.selectedIndex = randomIndex(select.length);
  });
}

const palette = [
  "#b2d884",
  "#44665c",
  "#daeac8",
  "#688e77",
  "#c2d5ad",
  "#385a52",
  "#a7c6a7",
  "#507460",
];
function paintWheel(canvas, names, angle = 0) {
  const ctx = canvas.getContext("2d");
  const center = canvas.width / 2;
  const radius = center - 13;
  const count = Math.max(names.length, 1);
  const arc = (2 * Math.PI) / count;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.save();
  ctx.translate(center, center);
  ctx.rotate(angle - Math.PI / 2 - arc / 2);
  for (let i = 0; i < count; i++) {
    ctx.fillStyle = palette[i % palette.length];
    ctx.strokeStyle = "#1a3736";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, radius, 0, arc);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.save();
    ctx.rotate(arc / 2);
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.font = "bold 27px system-ui, sans-serif";
    ctx.fillStyle = i % 2 ? "#f5faef" : "#1c3936";
    ctx.fillText(names[i] || "无赛道", radius - 20, 0, radius - 100);
    ctx.restore();
    ctx.rotate(arc);
  }
  ctx.restore();
  ctx.strokeStyle = "#90ad92";
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.arc(center, center, radius + 4, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = "#1b3737";
  ctx.beginPath();
  ctx.arc(center, center, radius * 0.22, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#d8f09c";
  ctx.font = "italic bold 48px Arial";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText("YX", center, center + 3);
}

// Show the winning track alongside a sample of the pool so long track lists stay legible.
function animateResult(canvas, pool, winner, done) {
  const others = pool.filter((item) => item !== winner);
  const slots = [winner];
  while (slots.length < 8 && others.length)
    slots.push(others.splice(randomIndex(others.length), 1)[0]);
  const at = randomIndex(slots.length);
  [slots[0], slots[at]] = [slots[at], slots[0]];
  const end = 2 * Math.PI * (4 - at / slots.length);
  const started = performance.now();
  function frame(now) {
    const progress = reducedMotion ? 1 : Math.min((now - started) / 1000, 1);
    paintWheel(canvas, slots, end * (1 - (1 - progress) ** 3));
    if (progress < 1) requestAnimationFrame(frame);
    else done();
  }
  requestAnimationFrame(frame);
}

if (byId("map-wheel")) {
  const cards = Array.from(document.querySelectorAll(".map-card"));
  const wheel = byId("map-wheel");
  const repeat = byId("repeat");
  const used = new Set();
  const controls = [
    "map-search",
    "map-tag",
    "map-stars",
    "repeat",
    "selected-only",
    "reset-wheel",
  ].map(byId);
  let pool = [];
  let busy = false;
  function refresh(redraw = true) {
    pool = [];
    let shown = 0;
    for (const card of cards) {
      const d = card.dataset;
      const tag = byId("map-tag").value;
      card.hidden =
        !d.name.includes(byId("map-search").value.trim()) ||
        (tag && (d.tag || "-") !== tag) ||
        (byId("map-stars").value && d.stars !== byId("map-stars").value);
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
    byId("shown-count").textContent = shown + " 张";
    byId("map-empty").hidden = shown !== 0;
    byId("pool-count").textContent = "当前可抽 " + pool.length + " 张赛道";
    byId("spin").disabled = busy || !pool.length;
    if (redraw) paintWheel(wheel, pool.slice(0, 8));
  }
  for (const ctrl of controls.filter((e) => e.id !== "reset-wheel")) {
    ctrl.addEventListener("input", () => refresh());
  }
  for (const card of cards) card.addEventListener("change", () => refresh());
  byId("spin").addEventListener("click", () => {
    if (busy || !pool.length) return;
    busy = true;
    byId("spin").disabled = true;
    for (const ctrl of controls) ctrl.disabled = true;
    for (const card of cards) card.querySelector("input").disabled = true;
    const winner = pool[randomIndex(pool.length)];
    byId("spin-result").textContent = "转盘抽取中…";
    animateResult(wheel, pool, winner, () => {
      used.add(winner);
      byId("spin-result").textContent = "抽中赛道 · " + winner;
      busy = false;
      for (const ctrl of controls) ctrl.disabled = false;
      for (const card of cards) card.querySelector("input").disabled = false;
      refresh(false);
    });
  });
  byId("reset-wheel").addEventListener("click", () => {
    used.clear();
    byId("spin-result").textContent = "等待抽取";
    refresh();
  });
  refresh();
}

const weeklyWheel = byId("weekly-wheel");
if (weeklyWheel) {
  const tracks = Array.from(
    document.querySelectorAll(".week-select option"),
  ).map((o) => o.dataset.name);
  if (weeklyWheel.dataset.winner) {
    animateResult(weeklyWheel, tracks, weeklyWheel.dataset.winner, () => {});
  } else {
    paintWheel(weeklyWheel, tracks.slice(0, 8));
  }
}
