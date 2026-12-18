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

function drawStatus(output, message, isError = false) {
  output.classList.toggle("error", isError);
  output.textContent = message;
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
    {
      name: card.dataset.name,
      image: card.querySelector("img").getAttribute("src"),
      stars: Number(card.dataset.stars),
    },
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
  const spinButton = byId("spin");
  const result = byId("spin-result");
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
    spinButton.disabled = busy || !pool.length;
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
      refresh(false);
      if (focused === spinButton && !focused.disabled && document.activeElement === document.body)
        focused.focus({ preventScroll: true });
    }
  }
  spinButton.addEventListener("click", spin);
  byId("reset-reel").addEventListener("click", () => {
    used.clear();
    drawStatus(result, "");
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
  const direct = weeklyForm.elements.map;
  const candidateSelect = weeklyForm.elements.choice;
  const spinButton = weeklyForm.querySelector('[value="draw"]');
  let busy = false;
  reel.update(JSON.parse(byId("weekly-tracks").textContent));
  if (stage.dataset.winner)
    reel.settle({
      name: stage.dataset.winner,
      image: stage.dataset.winnerImage,
      stars: Number(stage.dataset.winnerStars),
    });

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

    if (direct) {
      direct.value = String(draw.map);
      direct.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  weeklyForm.addEventListener("submit", async (event) => {
    if (busy) return event.preventDefault();
    const action = event.submitter?.value;
    if (action === "select" && !direct.value) {
      event.preventDefault();
      drawStatus(result, "请先抽图或直接指定赛道。", true);
      return;
    }
    if (action === "poll") {
      const end = weeklyForm.elements.vote_deadline.value;
      if (candidateSelect.selectedOptions.length < 2 || !end || end >= weeklyForm.elements.deadline.value) {
        event.preventDefault();
        drawStatus(result, "请至少选择两张候选赛道，并将投票截止时间设在提交截止之前。", true);
      }
      return;
    }
    if (action !== "draw") return;
    event.preventDefault();
    busy = true;
    const focused = document.activeElement;
    const data = new FormData(weeklyForm);
    data.set("action", "draw");
    const controls = weeklyForm.querySelectorAll("button:enabled, input:enabled");
    for (const control of controls) control.disabled = true;
    drawStatus(result, "正在抽图…");
    try {
      const response = await fetch(
        weeklyForm.getAttribute("action") || location.href,
        {
          method: "POST",
          body: data,
          headers: { Accept: "application/json" },
          redirect: "error",
        },
      );
      const draw = await response.json();
      if (!response.ok) {
        drawStatus(result, draw.error || "暂时无法抽图，请刷新后再试。", true);
        return;
      }
      if (draw.week_url && location.pathname !== draw.week_url) {
        history.replaceState(history.state, "", draw.week_url);
        byId("delete-draft").hidden = false;
      }
      reel.update(draw.tracks, true);
      await reel.spin(draw.winner, !reducedMotion);
      showDraw(draw);
      const winner = draw.tracks.find((track) => track.name === draw.winner);
      drawStatus(result, `${draw.winner}，${winner.stars} 星`);
    } catch {
      drawStatus(result, "未能读取抽图结果，请刷新查看抽取记录。", true);
    } finally {
      busy = false;
      for (const control of controls) control.disabled = false;
      if (focused === spinButton && document.activeElement === document.body)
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
