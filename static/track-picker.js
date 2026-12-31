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

  // Reset only the search criteria. The draw history and checked tracks survive.
  const filters = input.closest(".filters");
  function resetFilters() {
    clear();
    if (!filters) return;
    for (const select of filters.querySelectorAll("select")) select.selectedIndex = 0;
    const controls = filters.closest(".track-controls") || filters;
    for (const box of controls.querySelectorAll('input[type="checkbox"]')) box.checked = false;
  }
  filters?.querySelector("[data-reset-filters]")?.addEventListener("click", () => {
    resetFilters();
    refresh();
  });
  return {
    get value() {
      return query;
    },
    clear,
    resetFilters,
  };
}

// The public roulette and the form pickers filter the same map card metadata.
function trackFilter(prefix, query) {
  const value = (suffix) =>
    document.getElementById(prefix + "-" + suffix).value;
  const stars = new Set(Array.from(
    document.querySelectorAll(`#${prefix}-stars input:checked, #${prefix}-stars option:checked`),
    (input) => input.value,
  ).filter(Boolean));
  const mode = value("tag-mode");
  // Explicitly show when the tag checkboxes do not participate in filtering.
  document.querySelector(`input[name="${prefix}-tags"]`)
    ?.closest("fieldset").toggleAttribute("disabled", mode === "untagged");
  const selected = Array.from(
    document.querySelectorAll(`input[name="${prefix}-tags"]:checked`),
    (input) => input.value,
  );
  return ({ name, stars: rating, tag: category }) => {
    if (
      !name.normalize("NFKC").toLowerCase().includes(query) ||
      (stars.size && !stars.has(rating))
    )
      return false;
    if (mode === "untagged") return !category;
    if (!selected.length) return true;

    const labels = (category || "-").split(",");
    if (mode === "all") return selected.every((tag) => labels.includes(tag));
    const hasMatch = selected.some((tag) => labels.includes(tag));
    return mode === "none" ? !hasMatch : hasMatch;
  };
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
  const query = bindTrackSearch(search, refreshResults);
  const filters = dialog.querySelector("#picker-filters");
  const results = dialog.querySelector(".track-results");
  const selectedOnly = dialog.querySelector("#picker-selected");
  const tools = dialog.querySelector(".track-tools");
  const confirm = dialog.querySelector("#picker-apply");
  const clear = dialog.querySelector("#picker-clear");
  let field, allowed, chosen;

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
        ? "已选 " + selected.length + " 张地图"
        : first
          ? first.dataset.name + " · " + first.dataset.stars + " 星" +
            (selected[0].hasAttribute("data-archived") ? "（已移出图池）" : "")
          : "选择地图";
    button.querySelector(".track-selection").textContent = summary;
    button.setAttribute(
      "aria-label",
      field.querySelector(".track-label").textContent + "，" + summary,
    );
  }

  function refresh() {
    const matches = trackFilter("picker", query.value);
    let count = 0;
    for (const card of cards) {
      const id = card.dataset.id;
      const input = card.querySelector("input");
      input.checked = chosen.has(id);
      card.hidden =
        !allowed.has(id) ||
        !matches(card.dataset) ||
        (selectedOnly.checked && !input.checked);
      if (!card.hidden) count++;
    }
    const empty = dialog.querySelector("#picker-empty");
    empty.hidden = count !== 0;
    if (!count)
      empty.textContent = selectedOnly.checked && !chosen.size
        ? "尚未选择赛道，请取消「仅看已选」。"
        : "没有符合条件的赛道，请调整筛选。";
    const minimum = field ? Number(field.dataset.minimum) : 0;
    const [first] = chosen;
    const current = field && !selectOf(field).multiple && byTrack.get(first);
    const status = dialog.querySelector("#picker-count");
    status.textContent = current
      ? "已选 " + current.dataset.name
      : "找到 " + count + " 张" +
        (field ? " · 已选 " + chosen.size + " 张" : "") +
        (minimum > 1 && chosen.size < minimum ? "（至少选 " + minimum + " 张）" : "");
    confirm.disabled = chosen.size < minimum;
    clear.hidden =
      !field || minimum > 0 || selectOf(field).multiple || !chosen.size;
    for (const button of tools.querySelectorAll("[data-mark]"))
      button.disabled = !count;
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
    query.resetFilters();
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
    const dateInput = select.form.querySelector("[data-track-date]");
    if (dateInput) {
      select.addEventListener("change", () => {
        dateInput.value = byTrack.get(select.value)?.dataset.releaseDate || "";
      });
    }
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
  const filterInputs = filters.querySelectorAll("input:not([type=search]), select");
  for (const control of [...filterInputs, selectedOnly]) {
    control.addEventListener("input", refreshResults);
  }
  dialog.querySelector(".map-grid").addEventListener("change", (event) => {
    const input = event.target;
    if (!selectOf(field).multiple) chosen.clear();
    if (input.checked) chosen.add(input.value);
    else chosen.delete(input.value);
    refresh();
  });
  for (const button of tools.querySelectorAll("[data-mark]")) {
    button.addEventListener("click", () => {
      for (const card of cards) {
        if (card.hidden) continue;
        if (button.dataset.mark === "yes") chosen.add(card.dataset.id);
        else chosen.delete(card.dataset.id);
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
