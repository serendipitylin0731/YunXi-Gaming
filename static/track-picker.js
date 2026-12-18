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

  return {
    get value() {
      return query;
    },
    clear() {
      input.value = "";
      query = "";
      composing = false;
    },
  };
}

// The public roulette and the form pickers filter the same map card metadata.
function trackFilter(prefix, query) {
  const value = (suffix) =>
    document.getElementById(prefix + "-" + suffix).value;
  const stars = value("stars");
  const mode = document.getElementById(prefix + "-tag-mode")?.value || "any";
  const selected = Array.from(
    document.querySelectorAll(`input[name="${prefix}-tags"]:checked`),
    (input) => input.value,
  );
  const singleTag = document.getElementById(prefix + "-tag")?.value;
  if (singleTag) selected.push(singleTag);
  return ({ name, stars: rating, tag: category }) => {
    if (
      !name.normalize("NFKC").toLowerCase().includes(query) ||
      (stars && stars !== rating)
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
  const modal = document.getElementById("match-map-picker");
  function dismiss() {
    if (modal?.open) modal.close();
    closePanel(dialog);
  }
  modal?.addEventListener("cancel", (event) => {
    event.preventDefault();
    dismiss();
  });
  const cards = Array.from(dialog.querySelectorAll(".map-card"));
  const byTrack = new Map(cards.map((card) => [card.dataset.id, card]));
  const fields = document.querySelectorAll(".track-field");
  const search = dialog.querySelector("#picker-search");
  const query = bindTrackSearch(search, refreshResults);
  const filters = dialog.querySelector("#picker-filters");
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

  function renderTrigger(field) {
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
          ? first.dataset.name + " · " + first.dataset.stars + " 星"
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
    dialog.querySelector("#picker-empty").hidden = count !== 0;
    const minimum = field ? Number(field.dataset.minimum) : 0;
    dialog.querySelector("#picker-count").textContent =
      "找到 " +
      count +
      " 张" +
      (field ? " · 已选 " + chosen.size + " 张" : "") +
      (minimum > 1 && chosen.size < minimum
        ? "（至少选 " + minimum + " 张）"
        : "");
    confirm.disabled = chosen.size < minimum;
    clear.hidden =
      !field || minimum > 0 || selectOf(field).multiple || !chosen.size;
    for (const button of tools.querySelectorAll("[data-mark]"))
      button.disabled = !count;
  }

  function refreshResults() {
    refresh();
    dialog.querySelector(".track-results").scrollTop = 0;
  }

  function open(nextField) {
    field = nextField;
    const select = field && selectOf(field);
    allowed = select
      ? new Set(Array.from(select.options, (o) => o.value))
      : new Set(byTrack.keys());
    chosen = new Set(select ? valuesOf(select).map((o) => o.value) : []);
    query.clear();
    for (const select of filters.querySelectorAll("select")) select.selectedIndex = 0;
    for (const box of filters.querySelectorAll('input[type="checkbox"]')) box.checked = false;
    selectedOnly.checked = false;
    tools.hidden = !select?.multiple;
    confirm.hidden = !select;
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
    const trigger = field?.querySelector(".track-trigger") || document.querySelector("[data-track-browse]");
    if (modal && field) {
      dialog.trigger?.setAttribute("aria-expanded", "false");
      dialog.trigger = trigger;
      dialog.returnY = window.scrollY;
      trigger.setAttribute("aria-expanded", "true");
      modal.append(dialog);
      dialog.hidden = false;
      modal.showModal();
    } else {
      const anchor = field ? select.form : trigger.closest(".panel");
      anchor.after(dialog);
      openPanel(dialog, trigger);
      if (dialog.hidden) return;
    }
    dialog.querySelector(".track-results").scrollTop = 0;
    search.focus();
  }

  for (const container of fields) {
    const select = selectOf(container);
    const button = container.querySelector(".track-trigger");
    if (modal) {
      button.setAttribute("aria-haspopup", "dialog");
      button.setAttribute("aria-controls", modal.id);
    }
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
    select.addEventListener("invalid", (event) => {
      event.preventDefault();
      if (dialog.hidden && select.form.querySelector(":invalid") === select)
        open(container);
    });
  }
  document
    .querySelector("[data-track-browse]")
    ?.addEventListener("click", () => open(null));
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
    dismiss();
  });
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !event.isComposing) {
      event.preventDefault();
      event.stopPropagation();
      dismiss();
    }
  });
  dialog
    .querySelector("[data-close]")
    .addEventListener("click", () => dismiss());
}

const trackDialog = document.getElementById("track-dialog");
if (trackDialog)
  setupTrackPicker(trackDialog);
