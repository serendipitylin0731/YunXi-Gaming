"use strict";

const byId = (id) => document.getElementById(id);
const reducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)",
).matches;

function closePanel(panel, restore = true) {
  panel.hidden = true;
  panel.trigger?.setAttribute("aria-expanded", "false");
  if (restore && panel.trigger) {
    panel.trigger.focus({ preventScroll: true });
    window.scrollTo({ top: panel.returnY, behavior: "instant" });
  }
}

function openPanel(panel, trigger) {
  if (!panel.hidden && panel.trigger === trigger) {
    closePanel(panel);
    return;
  }
  panel.trigger?.setAttribute("aria-expanded", "false");
  panel.trigger = trigger;
  panel.returnY = window.scrollY;
  trigger.setAttribute("aria-expanded", "true");
  trigger.setAttribute("aria-controls", panel.id);
  panel.hidden = false;
  panel.focus({ preventScroll: true });
  panel.scrollIntoView({ block: panel.offsetHeight > window.innerHeight - 100 ? "start" : "nearest" });
}

document.addEventListener("click", (event) => {
  const opener = event.target.closest("[data-open-dialog]");
  if (opener) {
    const panel = byId(opener.dataset.openDialog);
    if (panel instanceof HTMLDialogElement) {
      if (opener.dataset.proof) {
        const image = panel.querySelector("img");
        image.src = opener.dataset.proof;
        image.alt = opener.getAttribute("aria-label");
        panel.addEventListener("close", () => image.removeAttribute("src"), { once: true });
      }
      if (opener.dataset.user) {
        panel.querySelector("[name=user]").value = opener.dataset.user;
        panel.querySelector("[data-account-name]").textContent = opener.dataset.member;
      }
      opener.setAttribute("aria-expanded", "true");
      panel.addEventListener("close", () => {
        opener.setAttribute("aria-expanded", "false");
        for (const form of panel.querySelectorAll("form")) form.reset();
        for (const details of panel.querySelectorAll("details[open]")) details.open = false;
        panel.scrollTop = 0;
        panel.querySelector(".game-form")?.scrollTo(0, 0);
      }, { once: true });
      panel.showModal();
      return;
    }
    const anchor = opener.closest(".map-card-entry, .table-wrap, .map-selection-tools, .page-heading");
    if (anchor) anchor.after(panel);
    openPanel(panel, opener);
  }
  const closer = event.target.closest("[data-close-dialog]");
  if (closer) {
    const panel = closer.closest(".form-dialog");
    if (panel instanceof HTMLDialogElement) panel.close();
    else closePanel(panel);
  }
});

byId("city-warning")?.showModal();

function randomIndex(length) {
  const space = 2 ** 32;
  const limit = space - (space % length);
  const sample = new Uint32Array(1);
  do {
    crypto.getRandomValues(sample);
  } while (sample[0] >= limit);
  return sample[0] % length;
}

for (const form of document.querySelectorAll("[data-poster-refresh]")) {
  const figure = form.closest(".poster");
  const button = form.querySelector("button");
  const caption = button.querySelector("span");
  const error = form.querySelector('[role="alert"]');
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    figure.setAttribute("aria-busy", "true");
    caption.textContent = "生成中…";
    error.hidden = true;
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: new FormData(form),
        redirect: "error",
      });
      if (!response.ok) throw new Error("Poster update failed");
      const { src } = await response.json();
      const current = figure.querySelector("img");
      const next = current.cloneNode(false);
      next.loading = "eager";
      next.src = src;
      await next.decode();
      current.replaceWith(next);
      for (const link of figure.querySelectorAll("a")) link.href = src;
    } catch {
      error.hidden = false;
    } finally {
      figure.removeAttribute("aria-busy");
      caption.textContent = "重新生成";
      button.disabled = false;
    }
  });
}

function drawStatus(output, message, isError = false) {
  output.classList.toggle("error", isError);
  output.textContent = message;
}

const confirmation = byId("confirm-action");
if (confirmation) {
  const accept = byId("confirm-accept");
  let approvedForm = null;
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.hasAttribute("data-confirm") || event.defaultPrevented || form === approvedForm) return;
    event.preventDefault();
    if (confirmation.open) return;

    const trigger = event.submitter;
    const destructive = ["delete", "remove_game", "remove_set"].includes(form.elements.action?.value);
    byId("confirm-title").textContent = trigger?.textContent.trim() || "确认操作";
    byId("confirm-message").textContent = form.dataset.confirm;
    accept.classList.toggle("confirm-delete", destructive);
    accept.textContent = destructive ? "确认删除" : "确认";
    accept.onclick = () => {
      confirmation.close();
      // Revalidate the original form and bypass only this synchronous resubmission.
      approvedForm = form;
      try {
        form.requestSubmit(trigger ?? undefined);
      } finally {
        approvedForm = null;
      }
    };
    trigger?.focus({ preventScroll: true });
    confirmation.showModal();
  });
}

function toggleFields(node, enabled) {
  node.hidden = !enabled;
  for (const field of node.querySelectorAll("input,textarea,select,button"))
    field.disabled = !enabled;
}
if (byId("kind")) {
  const raceForm = byId("kind").form;
  const raceError = byId("roster-error");
  const normalizeDriver = (name) => name.trim().normalize("NFKC").toLowerCase();
  function rosterNames(key) {
    const selected = Array.from(raceForm.elements[key + "_ids"].selectedOptions, (o) => o.text);
    const guests = raceForm.elements[key].value.split(/[,，、\n]+/);
    return [...selected, ...guests].map(normalizeDriver).filter(Boolean);
  }
  function syncRosters(submitting = false) {
    const duel = byId("kind").value === "duel";
    const teams = duel ? [rosterNames("roster0"), rosterNames("roster1")] : [rosterNames("players")];
    let message = "";
    const all = teams.flat();
    if (new Set(all).size !== all.length) message = "车手不能重复参赛，请检查注册及外部车手名单。";
    else if (submitting && teams.some((team, i) => duel
      ? !team.length && !Number(raceForm.elements["roster" + i].dataset.locked)
      : team.length < 2))
      message = duel ? "双方各需至少一名车手。" : "混战至少需要两名车手。";
    raceError.textContent = message;
    raceError.hidden = !message;
    return !message;
  }
  const picker = byId("roster-picker");
  const list = picker.querySelector(".roster-list");
  const entries = Array.from(list.querySelectorAll("label"), (label) => ({
    label, box: label.querySelector("input"), name: normalizeDriver(label.dataset.nick), display: normalizeDriver(label.dataset.label),
  }));
  const search = picker.querySelector(".roster-search");
  const query = bindTrackSearch(search, filterDrivers);
  const tabs = picker.querySelectorAll(".roster-tabs button");
  let trigger, target, teamFilter;
  function filterDrivers() {
    let shown = 0;
    for (const { label, display } of entries) {
      label.hidden = (teamFilter && label.dataset.team !== teamFilter) ||
        !(display.includes(query.value) || label.dataset.uid.includes(query.value));
      if (!label.hidden) shown++;
    }
    list.querySelector("p").hidden = shown > 0;
    list.scrollTop = 0;
  }
  function selectTeam(tab) {
    teamFilter = tab.dataset.team;
    for (const button of tabs) button.setAttribute("aria-pressed", String(button === tab));
    filterDrivers();
  }
  for (const tab of tabs) tab.addEventListener("click", () => selectTeam(tab));
  function countDrivers() {
    const count = list.querySelectorAll("input:checked").length;
    picker.querySelector("[data-count]").textContent = "已选 " + count + " 人";
  }
  // Keep the list and its scroll position intact while toggling checkboxes.
  list.addEventListener("change", countDrivers);
  for (const button of raceForm.querySelectorAll("[data-roster]")) {
    const key = button.dataset.roster;
    const select = raceForm.elements[key + "_ids"];
    const summary = button.closest(".roster-field").querySelector(".roster-summary");
    const initial = select.cloneNode(true);
    const caption = button.textContent;
    const names = summary.textContent;
    raceForm.addEventListener("reset", () => {
      select.replaceChildren(...initial.cloneNode(true).children);
      button.textContent = caption;
      summary.textContent = names;
      raceError.hidden = true;
    });
    button.addEventListener("click", () => {
      trigger = button;
      target = select;
      const selected = new Set(Array.from(target.selectedOptions, (o) => o.value));
      const other = new Set(key === "players" ? [] :
        rosterNames(key === "roster0" ? "roster1" : "roster0"));
      for (const { label, box, name } of entries) {
        box.checked = selected.has(box.value);
        box.disabled = !box.checked && other.has(name);
        label.title = box.disabled ? "已在对方名单中" : "";
      }
      const teamName = raceForm.elements[key.replace("roster", "side")];
      const side = key === "players" ? "多人混战" : teamName.value.trim() || teamName.placeholder;
      picker.querySelector("h2").textContent = side + " · 选择注册车手";
      query.clear();
      selectTeam(tabs[0]);
      countDrivers();
      button.setAttribute("aria-expanded", "true");
      picker.showModal();
    });
  }
  picker.querySelector("[data-apply]").addEventListener("click", () => {
    const selected = entries.filter(({ box }) => box.checked);
    target.replaceChildren(...selected.map(({ label, box }) =>
      new Option(label.dataset.nick, box.value, true, true)));
    trigger.closest(".roster-field").querySelector(".roster-summary").textContent =
      selected.map(({ label }) => label.dataset.label).join("、") || "尚未选择";
    trigger.textContent = selected.length ? "已选 " + selected.length + " 人 · 修改" : "选择注册车手";
    syncRosters();
    picker.close();
  });
  picker.addEventListener("close", () => trigger.setAttribute("aria-expanded", "false"));
  raceForm.addEventListener("input", (event) => {
    if (event.target.matches("textarea") && !event.isComposing) syncRosters();
  });
  raceForm.addEventListener("compositionend", () => syncRosters());
  raceForm.addEventListener("submit", (event) => {
    if (!syncRosters(true)) {
      event.preventDefault();
      raceError.scrollIntoView({ block: "center" });
    }
  });
  const syncKind = () => {
    raceError.hidden = true;
    for (const container of document.querySelectorAll("[data-kind]")) {
      toggleFields(container, container.dataset.kind === byId("kind").value);
    }
    syncRosters();
  };
  const syncPool = () => {
    const custom = byId("pool-mode").value === "custom";
    toggleFields(byId("choose-pool"), custom);
    const picker = byId("track-dialog");
    if (!custom && picker?.open) picker.close();
  };
  byId("kind").addEventListener("change", syncKind);
  if (byId("pool-mode")) {
    byId("pool-mode").addEventListener("change", syncPool);
    syncKind();
    syncPool();
  }
}
// Mouse users can page across a long set without a horizontal trackpad.
for (const controls of document.querySelectorAll(".round-navigation")) {
  const [prev, next] = controls.querySelectorAll("button");
  const strip = byId(next.getAttribute("aria-controls"));
  function updateNavigation() {
    const range = strip.scrollWidth - strip.clientWidth;
    controls.hidden = range < 2;
    prev.disabled = strip.scrollLeft <= 1;
    next.disabled = strip.scrollLeft >= range - 1;
  }
  function page(direction) {
    const [first, second] = strip.children;
    const start = first.getBoundingClientRect();
    const step = second.getBoundingClientRect().left - start.left;
    const count = 1 + Math.max(0, Math.floor((strip.clientWidth - start.width) / step));
    strip.scrollBy({ left: direction * count * step, behavior: reducedMotion ? "instant" : "smooth" });
  }
  prev.addEventListener("click", () => page(-1));
  next.addEventListener("click", () => page(1));
  strip.addEventListener("scroll", updateNavigation, { passive: true });
  if (window.ResizeObserver) new ResizeObserver(updateNavigation).observe(strip);
  updateNavigation();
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
  const trackEditor = byId("edit-track-tags");
  if (trackEditor) {
    const form = trackEditor.querySelector("form");
    const save = form.querySelector("button");
    const close = trackEditor.querySelector("[data-close-dialog]");
    const message = byId("track-tag-error");
    const feedback = byId("track-tag-feedback");
    let editing;
    let feedbackTimer;
    function prefill({ tag, stars }) {
      form.elements.stars.value = stars;
      form.elements.original_stars.value = stars;
      form.elements.original_tags.value = tag;
      const labels = tag.split(",");
      for (const input of form.querySelectorAll('input[name="tags"]')) {
        input.checked = labels.includes(input.value);
      }
    }
    function updateCard(card, { tag, stars, next_id }) {
      if (!card) return;
      if (Number(card.dataset.stars) !== stars) {
        card.dataset.stars = stars;
        card.querySelector(".map-stars").textContent = stars + " 星";
        const entry = card.closest(".map-card-entry") || card;
        const grid = entry.parentElement;
        const next = grid.querySelector(`.map-card[data-id="${next_id}"]`);
        grid.insertBefore(entry, next?.closest(".map-card-entry") || next);
      }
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
    document.querySelector(".catalog").addEventListener("click", (event) => {
      const button = event.target.closest('[data-open-dialog="edit-track-tags"]');
      if (!button) return;
      editing = button.previousElementSibling;
      const track = editing.dataset;
      form.elements.map.value = track.id;
      trackEditor.querySelector("h2").textContent = "修改赛道属性 · " + track.name;
      message.hidden = true;
      prefill(track);
    });
    trackEditor.addEventListener("cancel", (event) => {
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
          tracks.get(editing.dataset.name).stars = result.stars;
          updateCard(editing, result);
          updateCard(document.querySelector(`#track-dialog .map-card[data-id="${editing.dataset.id}"]`), result);
          prefill(result);
          refresh(!busy);
        }
        if (response.ok) {
          trackEditor.close();
          window.scrollTo({ top: position, behavior: "instant" });
          feedback.hidden = false;
          feedback.textContent = "赛道属性已保存。";
          clearTimeout(feedbackTimer);
          feedbackTimer = setTimeout(() => { feedback.hidden = true; }, 3000);
        } else {
          message.textContent = result.error || "赛道属性未保存，请重试。";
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
  const selectedOnly = byId("selected-only");
  const used = new Set();
  const controls = [
    ...document.querySelectorAll("#map-filters input, #map-filters select"),
    byId("map-reset-filters"),
    repeat,
    selectedOnly,
    byId("reset-reel"),
    poolButton,
    byId("mark-maps"),
    byId("invert-maps"),
    byId("clear-maps"),
  ];
  let pool = [];
  let busy = false;
  function refresh(redraw = true) {
    pool = [];
    let shown = 0;
    let checked = 0;
    let eligible = 0;
    const matches = trackFilter("map", query.value);
    for (const card of cards) {
      const d = card.dataset;
      card.hidden = !matches(d);
      if (trackEditor) card.parentElement.hidden = card.hidden;
      const selected = card.querySelector("input").checked;
      if (selected) checked++;
      if (card.hidden) continue;
      shown++;
      if (selectedOnly.checked && !selected) continue;
      eligible++;
      if (repeat.checked || !used.has(d.name)) pool.push(tracks.get(d.name));
    }
    byId("mark-maps").disabled = busy || !shown;
    byId("invert-maps").disabled = busy || !shown;
    byId("clear-maps").disabled = busy || (!checked && !selectedOnly.checked);
    byId("shown-count").textContent = checked ? `已选 ${checked} · 可抽 ${pool.length}` : `${shown} 张`;
    byId("map-empty").hidden = shown !== 0;
    let hint = `当前可抽 ${pool.length} 张赛道`;
    if (!shown) hint = "没有匹配赛道，请调整筛选";
    else if (!eligible) hint = checked ? "已选赛道不在筛选结果中" : "请勾选赛道，或关闭仅从勾选赛道抽取";
    else if (!pool.length) hint = "已抽完，点击重置可重新抽取";
    else if (selectedOnly.checked) hint = `已选 ${checked} 张，当前可抽 ${pool.length} 张`;
    byId("pool-count").textContent = hint;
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
      selectedOnly.checked = true;
      refresh();
    });
  }
  byId("clear-maps").addEventListener("click", () => {
    for (const card of cards) card.querySelector("input").checked = false;
    selectedOnly.checked = false;
    refresh();
  });
  for (const card of cards) card.addEventListener("change", (event) => {
    if (event.target.checked) selectedOnly.checked = true;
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
  const formError = byId("weekly-error");
  const deadline = weeklyForm.elements.deadline;
  const voteEnd = weeklyForm.elements.vote_deadline;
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

  // The first submit button is the draw action, which saves and replaces the track.
  weeklyForm.addEventListener("keydown", (event) => {
    if (!event.target.matches("input") || event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    if (event.target.name === "title") deadline.focus();
  });

  function showWeekError(input, message) {
    const field = input.closest(".track-field, label");
    const control = field.querySelector(".track-trigger:not([hidden])") || input;
    field.after(formError);
    formError.textContent = message;
    formError.hidden = false;
    control.focus();
    formError.scrollIntoView({ block: "nearest" });
  }
  weeklyForm.addEventListener("change", () => { formError.hidden = true; });
  weeklyForm.addEventListener("submit", async (event) => {
    if (busy) return event.preventDefault();
    formError.hidden = true;
    const action = event.submitter?.value;
    if ((action === "select" || action === "select_all") && !direct.value) {
      event.preventDefault();
      showWeekError(direct, "请先抽图或直接指定赛道。");
      return;
    }
    if (action === "poll") {
      if (candidateSelect.selectedOptions.length < 2) {
        event.preventDefault();
        showWeekError(candidateSelect, "请至少选择两张候选赛道。");
      } else if (!voteEnd.value || voteEnd.value >= deadline.value) {
        event.preventDefault();
        showWeekError(voteEnd, "请将投票截止时间设在提交截止之前。");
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

for (const settings of document.querySelectorAll(".stage-settings")) {
  const mode = settings.querySelector("[name=scoring]");
  const tools = settings.querySelector("[data-hp-tools]");
  const bulk = tools.querySelector("[data-all-hp]");
  const fields = settings.querySelectorAll("[data-driver-hp]");
  function syncHealth() {
    const health = mode.value === "hp";
    settings.querySelector("[data-points]").hidden = mode.value !== "points";
    settings.querySelector("[data-wins]").hidden = mode.value !== "wins";
    toggleFields(tools, health);
    for (const section of settings.querySelectorAll("[data-convert]"))
      toggleFields(section, mode.value === section.dataset.convert);
    for (const field of fields) {
      const selected = field.parentElement.querySelector("[type=checkbox]").checked;
      field.hidden = field.disabled = !health || !selected;
    }
  }
  settings.addEventListener("change", syncHealth);
  tools.querySelector("[data-fill-hp]").addEventListener("click", () => {
    if (bulk.reportValidity()) for (const field of fields) field.value = bulk.value;
  });
  syncHealth();
}

function bindRoundEditor(form) {
  const rows = Array.from(form.querySelectorAll(".entry-row:not(.entry-labels)"), (node) => ({
    time: node.querySelector('[name^="time"]'),
    dnf: node.querySelector('[type="checkbox"]'),
    damage: node.querySelector('[name^="damage"]'),
    place: node.querySelector(".live-place"),
    gap: node.querySelector(".live-gap"),
    savedTime: "",
  }));
  const error = form.querySelector("[data-race-error]");
  function updatePlaces() {
    const results = [];
    for (const row of rows) {
      const { time, dnf, damage, place, gap } = row;
      place.textContent = gap.textContent = "";
      dnf.checked = time.value === "未完成";
      if (damage) {
        damage.setCustomValidity(damage.valueAsNumber > 0 && !time.value
          ? "未上场的车手不能扣血，请先填写用时或勾选未完成。" : "");
      }
      time.setCustomValidity(time.value === "0.00.00" ? "用时必须大于零。" : "");
      if (!time.value || !time.validity.valid) continue;
      const [m, s, c] = time.value.split(".").map(Number);
      const ticks = dnf.checked ? Infinity : (60 * m + s) * 100 + c;
      results.push({ row, ticks, index: Number(time.name.slice(4)) });
    }
    results.sort((a, b) => a.ticks - b.ticks || a.index - b.index);
    results.forEach(({ row, ticks }, index) => {
      row.place.textContent = index + 1;
      if (index && Number.isFinite(ticks)) {
        row.gap.textContent = "+" + ((ticks - results[0].ticks) / 100).toFixed(2) + " 秒";
      }
    });
    error.hidden = results.length <= 6;
    error.textContent = "每小局请录入 1 至 6 名上场选手的成绩。";
    return results.length;
  }

  rows.forEach((row, index) => {
    const { time, dnf } = row;
    dnf.addEventListener("input", () => {
      if (dnf.checked) {
        row.savedTime = time.value;
        time.value = "未完成";
      } else {
        time.value = row.savedTime;
      }
    });
    time.addEventListener("input", (event) => {
      if (!event.isComposing && /^\d{5}$/.test(time.value))
        time.value = time.value.replace(/^(\d)(\d{2})(\d{2})$/, "$1.$2.$3");
    });
    time.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      if (!time.reportValidity()) return;
      const next = rows[index + 1]?.time;
      if (next) {
        next.focus();
        next.select();
      } else {
        form.closest("dialog").querySelector('[type="submit"]').focus();
      }
    });
  });
  updatePlaces();
  form.addEventListener("reset", () => queueMicrotask(() => {
    for (const row of rows) row.savedTime = "";
    updatePlaces();
  }));
  form.addEventListener("input", updatePlaces);
  form.addEventListener("submit", (event) => {
    const count = updatePlaces();
    if (count === 0 || count > 6) {
      event.preventDefault();
      error.hidden = false;
      error.scrollIntoView({ block: "nearest" });
    }
  });
}

for (const form of document.querySelectorAll(".game-form")) bindRoundEditor(form);

for (const proofType of document.querySelectorAll("[data-proof-type]")) {
  const { photo, passcode } = proofType.form.elements;
  function syncProofType() {
    for (const input of [photo, passcode]) {
      const active = input === (proofType.value === "qr" ? photo : passcode);
      input.disabled = !active;
      input.required = active;
      input.closest("label").hidden = !active;
    }
  }
  proofType.addEventListener("change", syncProofType);
  proofType.form.addEventListener("reset", () => queueMicrotask(syncProofType));
  syncProofType();
}

const weekSubmission = byId("submit-week-result");
if (weekSubmission) {
  function followSubmissionLink() {
    if (location.hash !== "#submit-week-result") return;
    const trigger = document.querySelector('[data-open-dialog="submit-week-result"]');
    if (!trigger) return;
    // Consume the shortcut so a refresh or a successful POST won't reopen the form.
    history.replaceState(history.state, "", location.pathname + location.search);
    if (weekSubmission.hidden) {
      // Keep the track and the regular submit button in view above the form.
      trigger.closest(".week-results").scrollIntoView({ block: "start" });
      openPanel(weekSubmission, trigger);
    }
    weekSubmission.querySelector('[name="time"]').focus({ preventScroll: true });
  }
  followSubmissionLink();
  window.addEventListener("hashchange", followSubmissionLink);
}

function bindShareCode(code) {
  code.addEventListener("click", () => code.select());
  const button = code.nextElementSibling;
  const status = code.parentElement.nextElementSibling;
  let timer;
  button.hidden = false;
  button.addEventListener("click", async () => {
    clearTimeout(timer);
    status.textContent = "";
    status.classList.remove("manual-copy");
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(code.value);
      } else {
        // The Clipboard API is unavailable on HTTP.
        code.select();
        if (!document.execCommand("copy")) throw new Error();
        button.focus({ preventScroll: true });
      }
      button.textContent = "已复制";
      status.textContent = "口令已复制";
      timer = setTimeout(() => {
        button.textContent = "复制";
        status.textContent = "";
      }, 2200);
    } catch {
      button.textContent = "复制";
      code.focus({ preventScroll: true });
      code.select();
      status.classList.add("manual-copy");
      status.textContent = "请手动复制";
    }
  });
}

document.querySelectorAll("[data-share-code]").forEach(bindShareCode);

const recordFilters = byId("record-filters");
if (recordFilters) {
  const cards = document.querySelectorAll(".record-track");
  const query = bindTrackSearch(byId("record-search"), refreshRecords);
  function refreshRecords() {
    const matches = trackFilter("record", query.value);
    let count = 0;
    for (const card of cards) {
      card.hidden = !matches(card.dataset);
      if (!card.hidden) count++;
    }
    byId("record-count").textContent = count + " / " + cards.length + " 张赛道";
    byId("record-empty").hidden = count > 0;
  }
  for (const control of recordFilters.querySelectorAll("select, input[type=checkbox]")) {
    control.addEventListener("change", refreshRecords);
  }
  refreshRecords();
}

for (const input of document.querySelectorAll(".photo-input input")) {
  const caption = input.nextElementSibling;
  caption.hidden = false;
  const showName = () => {
    caption.lastElementChild.textContent = input.files[0]?.name || "未选择图片";
  };
  showName();
  input.addEventListener("change", showName);
  input.form.addEventListener("reset", () => queueMicrotask(showName));
}

const avatarForm = byId("avatar-form");
if (avatarForm) {
  const preview = byId("avatar-preview");
  const error = byId("avatar-error");
  const input = avatarForm.elements.avatar;
  const change = avatarForm.querySelector("button");
  change.addEventListener("click", () => input.click());

  if (preview) {
    avatarForm.addEventListener("submit", (event) => {
      if (!preview.hidden) return;
      event.preventDefault();
      error.textContent = input.files.length ? "正在检查图片，请稍候。" : "请先选择头像。";
      error.hidden = false;
      change.focus();
    });
  }

  function rejectFile(message) {
    input.value = "";
    error.textContent = message;
    error.hidden = false;
  }

  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (preview) {
      preview.hidden = true;
      change.textContent = "选择头像";
    }
    if (!file) return;
    error.hidden = true;
    if (file.size > 2 * 1024 * 1024) return rejectFile("头像文件不能超过 2 MB。");
    if (file.type && !["image/jpeg", "image/png", "image/webp"].includes(file.type))
      return rejectFile("请选择静态 JPG、PNG 或 WebP 图片。");
    const image = new Image();
    image.src = URL.createObjectURL(file);
    try {
      await image.decode();
      if (input.files[0] !== file) return;
      if (Math.max(image.naturalWidth, image.naturalHeight) > 4096)
        return rejectFile("头像宽、高均不能超过 4096 像素。");
      if (preview) {
        preview.src = image.src;
        await preview.decode();
        if (input.files[0] !== file) return;
        preview.hidden = false;
        error.hidden = true;
        change.textContent = "重新选择";
        return;
      }
    } catch {
      if (input.files[0] === file)
        rejectFile("图片无法读取，请选择静态 JPG、PNG 或 WebP 图片。");
      return;
    } finally {
      URL.revokeObjectURL(image.src);
    }
    change.disabled = true;
    change.textContent = "上传中…";
    avatarForm.requestSubmit();
  });
}

// Render numbered keycaps even on devices without a color emoji font.
// Keep this a presentation change only, leaving the Markdown source untouched.
for (const paragraph of document.querySelectorAll(".markdown-body p")) {
  for (const node of [...paragraph.childNodes]) {
    if (node.nodeType !== Node.TEXT_NODE) continue;
    const tokens = node.data.split(/(\d\uFE0F?\u20E3|🔟)/u);
    if (tokens.length === 1) continue;
    node.replaceWith(...tokens.map((text, index) => {
      if (index % 2 === 0) return text;
      const key = document.createElement("span");
      key.className = "news-keycap";
      key.textContent = text === "🔟" ? "10" : text[0];
      return key;
    }));
  }
}

const linkDriver = byId("link-driver");
if (linkDriver) {
  const form = linkDriver.querySelector("form");
  const select = form.elements.user;
  const options = Array.from(select.options);
  const search = form.querySelector("input[type=search]");
  const query = bindTrackSearch(search, filterMembers);
  let joined;
  function updateTarget() {
    form.querySelector("button").disabled = !select.value;
    form.querySelector("[data-destination]").textContent =
      select.value ? "迁移至 " + select.selectedOptions[0].text : (select.length ? "请选择队内成员" : "没有匹配的可选成员");
  }
  function filterMembers() {
    select.replaceChildren(...options.filter(o => !joined.has(o.value) &&
      o.text.normalize("NFKC").toLowerCase().includes(query.value)));
    select.selectedIndex = -1;
    updateTarget();
  }
  select.addEventListener("change", updateTarget);
  for (const button of document.querySelectorAll('[data-open-dialog="link-driver"]')) {
    button.addEventListener("click", () => {
      joined = new Set(button.closest("details").dataset.joined.split(","));
      form.elements.match.value = button.dataset.match;
      form.elements.driver.value = button.dataset.driver;
      form.querySelector("[data-source]").textContent = button.dataset.title + " · " + button.dataset.driver;
      query.clear();
      filterMembers();
    });
  }
}
