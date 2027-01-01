"use strict";

function bindTrackSearch(input, refresh) {
  const normalize = () => input.value.trim().normalize("NFKC").toLowerCase();
  let query = normalize();
  let composing = false;

  function commit() {
    if (composing) return;
    const next = normalize();
    if (next === query) return;
    query = next;
    refresh();
  }

  input.addEventListener("compositionstart", () => {
    composing = true;
  });
  input.addEventListener("compositionend", () => {
    composing = false;
    // Read the confirmed text after the IME's final input event.
    requestAnimationFrame(commit);
  });
  input.addEventListener("input", (event) => {
    if (!event.isComposing) commit();
  });

  function clear() {
    input.value = "";
    query = "";
    composing = false;
  }

  return {
    get value() { return query; },
    clear,
  };
}

// The catalog, every picker and personal records use the same filter rules.
// The returned predicate only reads a snapshot, never the DOM for each card.
function bindTrackFilters(prefix, refresh) {
  const root = document.getElementById(prefix + "-filters");
  const search = root.querySelector('input[type="search"]');
  const query = bindTrackSearch(search, refresh);
  const groups = Array.from(root.querySelectorAll("[data-facet]"));
  const untagged = root.querySelector("[data-untagged]");
  const mode = root.querySelector(".filter-rule");
  const tags = root.querySelectorAll(`[name="${prefix}-tags"], [name="${prefix}-exclude"]`);
  const reset = root.querySelector("[data-reset-filters]");
  const onlySelected = root.closest(".track-controls")?.querySelector("#picker-selected");

  function resetGroup(group) {
    for (const box of group.querySelectorAll("input")) box.checked = box.defaultChecked;
  }
  function clear() {
    query.clear();
    for (const group of groups) resetGroup(group);
    if (onlySelected) onlySelected.checked = false;
  }
  reset.addEventListener("click", () => {
    clear();
    refresh();
  });
  for (const group of groups) {
    group.querySelector("[data-reset-group]").addEventListener("click", () => {
      resetGroup(group);
      refresh();
    });
  }

  root.addEventListener("change", ({ target }) => {
    if (target === search) return;
    if (target.checked && target === untagged) {
      for (const box of tags) box.checked = false;
    } else if (target.checked && target.type === "checkbox" && !target.closest('[data-facet="stars"]')) {
      // The last choice wins if a tag moves between include and exclude.
      untagged.checked = false;
      for (const box of tags)
        if (box !== target && box.value === target.value) box.checked = false;
    }
    refresh();
  });
  onlySelected?.addEventListener("change", refresh);

  function read() {
    const checked = (group) => Array.from(
      root.querySelectorAll(`[name="${prefix}-${group}"]:checked`), (box) => box.value,
    );
    const stars = checked("stars");
    const include = checked("tags");
    const exclude = checked("exclude");
    const all = mode.querySelector(":checked").value === "all";
    const noTags = untagged.checked;
    const text = query.value;
    for (const group of groups) {
      const empty = !group.querySelector('input[type="checkbox"]:checked');
      group.querySelector("[data-reset-group]").setAttribute("aria-pressed", String(empty));
    }

    const summary = [
      text && `“${text}”`,
      stars.length && stars.join("、") + " 星",
      noTags && "仅无标签",
      include.length && "包含" + include.join(all ? "和" : "或"),
      exclude.length && "排除" + exclude.join("、"),
    ].filter(Boolean).join(" · ");
    function matches({ name, stars: rating, tag }) {
      if (text && !name.normalize("NFKC").toLowerCase().includes(text)) return false;
      if (stars.length && !stars.includes(rating)) return false;
      if (noTags) return !tag;
      const labels = tag ? tag.split(",") : [];
      const has = (label) => labels.includes(label);
      if (exclude.some(has)) return false;
      return !include.length || (all ? include.every(has) : include.some(has));
    }
    return { matches, summary };
  }
  return { read, clear };
}

function setupTrackPicker(dialog) {
  dialog.addEventListener("close", () => {
    dialog.trigger?.setAttribute("aria-expanded", "false");
  });
  const cards = Array.from(dialog.querySelectorAll(".map-card"));
  const byTrack = new Map(cards.map((card) => [card.dataset.id, card]));
  const browse = document.querySelector("[data-track-browse]");
  const pool = browse?.dataset.trackBrowse.split(",") || [];
  const fields = document.querySelectorAll(".track-field");
  const search = dialog.querySelector("#picker-search");
  const filters = bindTrackFilters("picker", refreshResults);
  const results = dialog.querySelector(".track-results");
  const selectedOnly = dialog.querySelector("#picker-selected");
  const tools = dialog.querySelector(".track-tools");
  const confirm = dialog.querySelector("#picker-apply");
  const clear = dialog.querySelector("#picker-clear");
  const toggle = dialog.querySelector("#toggle-filters");
  let field, allowed, chosen;

  function expandFilters(open) {
    toggle.setAttribute("aria-expanded", String(open));
    toggle.querySelector("span").textContent = open ? "收起" : "筛选";
    toggle.setAttribute("aria-label", open ? "收起筛选" : "展开筛选");
  }
  toggle.addEventListener("click", () => {
    expandFilters(toggle.getAttribute("aria-expanded") !== "true");
  });

  const selectOf = (field) => field.querySelector(".track-value");
  const namesOf = (text) =>
    text.value
      .split(/[,，、;；\n]+/)
      .map((name) => name.trim())
      .filter(Boolean);
  const valuesOf = (select) =>
    Array.from(select.selectedOptions).filter((o) => o.value);

  // Only the current map is rendered for each round. Reuse the catalog and
  // hydrate the full choice list once, when that particular round is edited.
  function useMatchPool(select) {
    if (!select?.hasAttribute("data-match-pool")) return;
    const initial = select.value;
    for (const id of pool) {
      const track = byTrack.get(id);
      if (track && id !== initial) select.add(new Option(track.dataset.name, id));
    }
    select.removeAttribute("data-match-pool");
  }
  for (const button of document.querySelectorAll(".random-map")) {
    button.addEventListener("click", () => {
      const select = button.form.elements.map;
      useMatchPool(select);
      const options = Array.from(select.options).filter((o) => o.value && !o.hasAttribute("data-archived"));
      if (options.length) {
        select.value = options[randomIndex(options.length)].value;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
  }

  function renderTrigger(field) {
    if (field.hasAttribute("data-edit-pool")) return;
    const select = selectOf(field);
    const selected = valuesOf(select);
    const button = field.querySelector(".track-trigger");
    const image = button.querySelector("img");
    const first = selected.length && byTrack.get(selected[0].value);
    image.hidden = !first;
    if (first) image.src = first.querySelector("img").getAttribute("src");
    const summary =
      selected.length > 1
        ? "已选 " + selected.length + " 张赛道"
        : first
          ? first.dataset.name + " · " + first.dataset.stars + " 星" +
            (selected[0].hasAttribute("data-archived") ? "（已移出图池）" : "")
          : "选择赛道";
    button.querySelector(".track-selection").textContent = summary;
    button.setAttribute(
      "aria-label",
      field.querySelector(".track-label").textContent + "，" + summary,
    );
  }

  function refresh() {
    const { matches, summary } = filters.read();
    dialog.querySelector("#picker-summary").textContent = summary;
    let count = 0;
    let selectedCount = 0;
    for (const card of cards) {
      const id = card.dataset.id;
      const input = card.querySelector("input");
      input.checked = chosen.has(id);
      card.hidden =
        !allowed.has(id) ||
        !matches(card.dataset) ||
        (selectedOnly.checked && !input.checked);
      if (!card.hidden) {
        count++;
        if (input.checked) selectedCount++;
      }
    }
    const empty = dialog.querySelector("#picker-empty");
    empty.hidden = count !== 0;
    if (!count) {
      const hiddenSelection = selectedOnly.checked && chosen.size;
      empty.querySelector("span").textContent = hiddenSelection
        ? "已选赛道都在当前筛选范围外。"
        : selectedOnly.checked ? "尚未选择赛道。" : "没有符合条件的赛道。";
      empty.querySelector("[data-show-all]").textContent = hiddenSelection ? "显示全部已选" : "显示全部赛道";
    }
    const minimum = field ? Number(field.dataset.minimum) : 0;
    const [first] = chosen;
    const current = field && !selectOf(field).multiple && byTrack.get(first);
    const status = dialog.querySelector("#picker-count");
    const outside = chosen.size - selectedCount;
    status.textContent = "找到 " + count + " 张" +
      (field ? " · 已选 " + (current ? current.dataset.name : chosen.size + " 张") : "") +
      (outside ? (current ? "（不在结果中）" : "（含筛选外 " + outside + " 张）") : "") +
      (minimum > 1 && chosen.size < minimum ? "（至少选 " + minimum + " 张）" : "");
    confirm.disabled = chosen.size < minimum;
    clear.hidden =
      !field || minimum > 0 || selectOf(field).multiple || !chosen.size;
    for (const button of tools.querySelectorAll("[data-mark]"))
      button.disabled = button.dataset.mark === "clear" ? !chosen.size : !count;
    const all = tools.querySelector('[data-mark="yes"]');
    all.textContent = count && count === selectedCount ? "取消全选" : "全选结果";
    all.dataset.unmark = String(count > 0 && count === selectedCount);
  }

  function refreshResults() {
    refresh();
    results.scrollTop = 0;
  }

  search.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    const first = results.querySelector(".map-card:not([hidden]) input:enabled");
    if (first) first.focus();
    else if (matchMedia("(pointer: coarse)").matches) search.blur();
  });
  // Skip the rest of a long checkbox list without submitting the parent form.
  results.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.matches("input:checked") && !confirm.disabled) {
      event.preventDefault();
      confirm.focus();
    }
  });

  function open(nextField) {
    field = nextField;
    const select = field && selectOf(field);
    useMatchPool(select);
    allowed = new Set(select ? Array.from(select.options, (o) => o.value) : pool);
    chosen = new Set(select ? valuesOf(select).map((o) => o.value) : []);
    filters.clear();
    expandFilters(!matchMedia("(max-height: 600px)").matches);
    dialog.querySelector("#picker-conditions").scrollTop = 0;
    tools.hidden = !select?.multiple;
    confirm.hidden = !select;
    confirm.textContent = field?.hasAttribute("data-edit-pool") ? "保存图池" : "确认选择";
    dialog.querySelector("#track-title").textContent = field
      ? field.querySelector(".track-label").textContent
      : "比赛图池";
    for (const card of cards) {
      const input = card.querySelector("input");
      input.type = select && !select.multiple ? "radio" : "checkbox";
      input.name = "picker-card";
      input.disabled = !select;
      card.querySelector(".map-check").hidden = !select;
    }
    refresh();
    const trigger = field?.querySelector(".track-trigger") || browse;
    dialog.trigger = trigger;
    trigger.setAttribute("aria-expanded", "true");
    dialog.showModal();
    results.scrollTop = 0;
    // Avoid covering the results with the virtual keyboard on touch screens.
    if (matchMedia("(pointer: fine)").matches) search.focus({ preventScroll: true });
  }

  for (const container of fields) {
    const select = selectOf(container);
    const button = container.querySelector(".track-trigger");
    if (container.hasAttribute("data-sync-names")) {
      const text = select.form.elements.names;
      function syncFromText() {
        const names = new Set(namesOf(text));
        for (const o of select.options) o.selected = names.has(o.dataset.name);
        renderTrigger(container);
      }
      text.addEventListener("input", syncFromText);
      syncFromText();
    }
    container.hidden = false;
    select.hidden = true;
    button.hidden = false;
    renderTrigger(container);
    button.addEventListener("click", () => open(container));
    select.addEventListener("change", () => renderTrigger(container));
    select.form.addEventListener("reset", () => queueMicrotask(() => renderTrigger(container)));
    select.addEventListener("invalid", (event) => {
      event.preventDefault();
      if (!dialog.open && select.form.querySelector(":invalid") === select)
        open(container);
    });
  }
  browse?.addEventListener("click", () => open(null));
  dialog.querySelector("[data-show-all]").addEventListener("click", () => {
    const showChosen = selectedOnly.checked && chosen.size > 0;
    filters.clear();
    selectedOnly.checked = showChosen;
    refreshResults();
    if (matchMedia("(pointer: fine)").matches) search.focus({ preventScroll: true });
  });
  dialog.querySelector(".map-grid").addEventListener("change", (event) => {
    const input = event.target;
    if (!selectOf(field).multiple) chosen.clear();
    if (input.checked) chosen.add(input.value);
    else chosen.delete(input.value);
    refresh();
  });
  for (const button of tools.querySelectorAll("[data-mark]")) {
    button.addEventListener("click", () => {
      if (button.dataset.mark === "clear") {
        chosen.clear();
        selectedOnly.checked = false;
      } else {
        for (const card of cards) {
          if (card.hidden) continue;
          const id = card.dataset.id;
          if (button.dataset.unmark === "true" || (button.dataset.mark === "invert" && chosen.has(id)))
            chosen.delete(id);
          else chosen.add(id);
        }
      }
      refresh();
    });
  }
  clear.addEventListener("click", () => {
    chosen.clear();
    refresh();
    confirm.focus();
  });
  confirm.addEventListener("click", () => {
    const select = selectOf(field);
    for (const option of select.options)
      option.selected =
        chosen.has(option.value) || (!option.value && chosen.size === 0);
    if (field.hasAttribute("data-sync-names")) {
      const text = select.form.elements.names;
      const known = new Set(Array.from(select.options, (o) => o.dataset.name));
      const unknown = namesOf(text).filter((name) => !known.has(name));
      text.value = [
        ...valuesOf(select).map((o) => o.dataset.name),
        ...unknown,
      ].join("\n");
      text.dispatchEvent(new Event("input", { bubbles: true }));
    }
    select.dispatchEvent(new Event("change", { bubbles: true }));
    dialog.close();
    if (field.hasAttribute("data-edit-pool")) select.form.requestSubmit();
  });
  dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
}

const trackDialog = document.getElementById("track-dialog");
if (trackDialog)
  setupTrackPicker(trackDialog);
