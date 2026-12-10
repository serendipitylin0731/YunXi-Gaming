"use strict";

const byId = (id) => document.getElementById(id);
const reducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)",
).matches;

document.addEventListener("click", (event) => {
  const opener = event.target.closest("[data-open-dialog]");
  if (opener) byId(opener.dataset.openDialog).showModal();
  const closer = event.target.closest("[data-close-dialog]");
  if (closer) closer.closest("dialog").close();
});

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

if (byId("map-reel")) {
  const cards = Array.from(document.querySelectorAll(".catalog .map-card"));
  const tracks = new Map(cards.map((card) => [
    card.dataset.name,
    { name: card.dataset.name, image: card.querySelector("img").getAttribute("src") },
  ]));
  const tagEditor = byId("edit-track-tags");
  if (tagEditor) {
    const form = tagEditor.querySelector("form");
    const save = form.querySelector("button");
    const close = tagEditor.querySelector("[data-close-dialog]");
    const message = byId("track-tag-error");
    const feedback = byId("track-tag-feedback");
    let editing;
    let feedbackTimer;
    function prefill(tag) {
      form.elements.original_tags.value = tag;
      const labels = tag.split(",");
      for (const input of form.querySelectorAll('input[name="tags"]')) {
        input.checked = labels.includes(input.value);
      }
    }
    function updateCard(card, tag) {
      if (!card) return;
      card.dataset.tag = tag;
      const chips = (tag ? tag.split(",") : []).map((label) => {
        const chip = document.createElement("span");
        chip.className = "map-tag";
        chip.textContent = label;
        return chip;
      });
      card.querySelector("[data-track-tags]").replaceChildren(...chips);
    }
    document.querySelector(".catalog").addEventListener("click", (event) => {
      const button = event.target.closest('[data-open-dialog="edit-track-tags"]');
      if (!button) return;
      editing = button.previousElementSibling;
      const track = editing.dataset;
      form.elements.map.value = track.id;
      tagEditor.querySelector("h2").textContent = "编辑标签 · " + track.name;
      message.hidden = true;
      prefill(track.tag);
    });
    tagEditor.addEventListener("cancel", (event) => {
      if (save.disabled) event.preventDefault();
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      close.disabled = save.disabled = true;
      message.hidden = true;
      const position = window.scrollY;
      try {
        const response = await fetch(form.getAttribute("action") || location.pathname, {
          method: "POST",
          headers: { Accept: "application/json" },
          body: new FormData(form),
          redirect: "error",
        });
        const result = await response.json();
        if (typeof result.tag === "string") {
          updateCard(editing, result.tag);
          updateCard(document.querySelector(`#track-dialog .map-card[data-id="${editing.dataset.id}"]`), result.tag);
          prefill(result.tag);
          refresh(!busy);
        }
        if (response.ok) {
          tagEditor.close();
          window.scrollTo({ top: position, behavior: "instant" });
          feedback.hidden = false;
          feedback.textContent = "赛道标签已保存。";
          clearTimeout(feedbackTimer);
          feedbackTimer = setTimeout(() => { feedback.hidden = true; }, 3000);
        } else {
          message.textContent = result.error || "标签未保存，请重试。";
          message.hidden = false;
        }
      } catch {
        message.textContent = "无法确认保存结果，请重试。";
        message.hidden = false;
      } finally {
        close.disabled = save.disabled = false;
      }
    });
  }
  const poolButton = byId("map-reel-pool");
  const reel = new TrackReel(byId("map-reel"), poolButton);
  const repeat = byId("repeat");
  const search = byId("map-search");
  const query = bindTrackSearch(search, () => refresh(!busy));
  const spinButtons = [byId("spin"), byId("map-reel-spin")];
  const used = new Set();
  const controls = [
    ...document.querySelectorAll("#map-filters input, #map-filters select"),
    repeat,
    byId("selected-only"),
    byId("reset-reel"),
    poolButton,
    byId("mark-maps"),
    byId("invert-maps"),
  ];
  let pool = [];
  let busy = false;
  function refresh(redraw = true) {
    pool = [];
    let shown = 0;
    const matches = trackFilter("map", query.value);
    for (const card of cards) {
      const d = card.dataset;
      card.hidden = !matches(d);
      if (tagEditor) card.parentElement.hidden = card.hidden;
      if (!card.hidden) {
        shown++;
        if (
          (!byId("selected-only").checked ||
            card.querySelector("input").checked) &&
          (repeat.checked || !used.has(d.name))
        )
          pool.push(tracks.get(d.name));
      }
    }
    byId("mark-maps").disabled = busy || !shown;
    byId("invert-maps").disabled = busy || !shown;
    byId("shown-count").textContent = shown + " 张";
    byId("map-empty").hidden = shown !== 0;
    byId("pool-count").textContent = "当前可抽 " + pool.length + " 张赛道";
    for (const button of spinButtons) button.disabled = busy || !pool.length;
    reel.update(pool, !redraw);
  }
  const filterInputs = controls.filter((e) => e !== search && e.matches("input, select"));
  for (const ctrl of filterInputs) {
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
  async function spin() {
    if (busy || !pool.length) return;
    busy = true;
    const focused = document.activeElement;
    for (const button of spinButtons) button.disabled = true;
    for (const ctrl of controls) ctrl.disabled = true;
    for (const card of cards) card.querySelector("input").disabled = true;
    const { name } = pool[randomIndex(pool.length)];
    const result = byId("spin-result");
    result.textContent = "正在抽图…";
    try {
      await reel.spin(name, !reducedMotion);
      used.add(name);
      result.textContent = "抽中赛道 · " + name;
    } catch {
      result.textContent = "未能完成抽图，请重试。";
    } finally {
      busy = false;
      for (const ctrl of controls) ctrl.disabled = false;
      for (const card of cards) card.querySelector("input").disabled = false;
      refresh(false);
      if (spinButtons.includes(focused) && !focused.disabled && document.activeElement === document.body)
        focused.focus({ preventScroll: true });
    }
  }
  for (const button of spinButtons) button.addEventListener("click", spin);
  byId("reset-reel").addEventListener("click", () => {
    used.clear();
    byId("spin-result").textContent = "等待抽取";
    refresh();
  });
  refresh();
}

const weeklyForm = byId("weekly-draw");
if (weeklyForm) {
  const stage = byId("weekly-reel");
  const poolButton = byId("weekly-reel-pool");
  const reel = new TrackReel(stage, poolButton);
  const result = byId("weekly-result");
  const direct = byId("weekly-map-form")?.elements.map;
  const candidateSelect = byId("create-week-ballot").querySelector("select");
  const buttons = [
    weeklyForm.querySelector("button"),
    byId("weekly-reel-spin"),
  ];
  let busy = false;
  let latestMap = stage.dataset.winner
    ? Array.from(direct?.options || []).find(
        (option) => option.dataset.name === stage.dataset.winner,
      )?.value
    : "";
  reel.update(JSON.parse(byId("weekly-tracks").textContent));
  if (stage.dataset.winner)
    reel.settle({ name: stage.dataset.winner, image: stage.dataset.winnerImage });

  function showDraw(draw) {
    const selected = new Set(
      Array.from(candidateSelect.selectedOptions, (option) => option.value),
    );
    const candidates = new Set(draw.candidate_ids.map(String));
    const options = Array.from(direct?.options || [])
      .filter((option) => candidates.has(option.value))
      .map(
        (option) =>
          new Option(
            option.text,
            option.value,
            false,
            selected.has(option.value),
          ),
      );
    candidateSelect.replaceChildren(...options);
    byId("weekly-ballot").hidden = options.length < 2;
    candidateSelect.dispatchEvent(new Event("change", { bubbles: true }));

    const history = draw.draws.map((entry, index) => {
      const label = document.createElement("span");
      label.textContent = `#${index + 1}　${entry.name}`;
      return label;
    });
    byId("weekly-history-items").replaceChildren(...history);
    byId("weekly-history").hidden = false;

    if (direct && (!direct.value || direct.value === latestMap)) {
      direct.value = String(draw.map);
      direct.dispatchEvent(new Event("change", { bubbles: true }));
    }
    latestMap = String(draw.map);
  }

  weeklyForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    const focused = document.activeElement;
    for (const button of [...buttons, poolButton]) button.disabled = true;
    result.textContent = "正在抽图…";
    try {
      const response = await fetch(
        weeklyForm.getAttribute("action") || location.href,
        {
          method: "POST",
          body: new FormData(weeklyForm),
          headers: { Accept: "application/json" },
          redirect: "error",
        },
      );
      const draw = await response.json();
      if (!response.ok) {
        result.textContent = draw.error || "暂时无法抽图，请刷新后再试。";
        return;
      }
      reel.update(draw.tracks, true);
      await reel.spin(draw.winner, !reducedMotion);
      showDraw(draw);
      result.textContent = "抽中赛道 · " + draw.winner;
    } catch {
      result.textContent = "未能读取抽图结果，请刷新查看抽取记录。";
    } finally {
      busy = false;
      for (const button of [...buttons, poolButton]) button.disabled = false;
      if (buttons.includes(focused) && document.activeElement === document.body)
        focused.focus({ preventScroll: true });
    }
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
