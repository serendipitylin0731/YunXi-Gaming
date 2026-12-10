"use strict";

class TrackReel {
  constructor(element, poolButton) {
    this.strip = element.querySelector(".reel-strip");
    this.empty = element.querySelector(".reel-empty");
    this.dialog = document.getElementById("reel-pool");
    this.tracks = [];
    this.preview = [];
    this.winner = "";
    if (typeof this.dialog?.showModal === "function") {
      poolButton.hidden = false;
      poolButton.addEventListener("click", () => this.openPool());
    }
  }

  update(tracks, keepPreview = false) {
    this.tracks = tracks;
    if (keepPreview) return;
    this.winner = "";
    this.show(tracks[0]);
  }

  neighbors(track) {
    if (!track || this.tracks.length < 2) return [null, track, null];
    const index = this.tracks.findIndex(({ name }) => name === track.name);
    const size = this.tracks.length;
    return [
      this.tracks[(index - 1 + size) % size],
      track,
      this.tracks[(index + 1) % size],
    ];
  }

  center(index) {
    return `translateX(calc((100% - var(--reel-card-width)) / 2 - ${index} * (var(--reel-card-width) + var(--reel-gap))))`;
  }

  card(track, tagName = "div", lazy = false) {
    const card = document.createElement(tagName);
    card.className = "reel-card";
    if (!track) return card;
    const image = document.createElement("img");
    image.src = track.image;
    image.alt = "";
    image.decoding = "async";
    if (lazy) image.loading = "lazy";
    const label = document.createElement("span");
    label.textContent = track.name;
    card.append(image, label);
    return card;
  }

  show(track) {
    this.preview = this.neighbors(track);
    this.strip.replaceChildren(...this.preview.map((item) => this.card(item)));
    this.strip.style.transform = this.center(1);
    this.empty.hidden = Boolean(track);
  }

  settle(track) {
    this.show(track);
    this.winner = track.name;
  }

  async spin(winner, animate) {
    const index = this.tracks.findIndex(({ name }) => name === winner);
    const track = this.tracks[index];
    if (!track) return;
    if (!animate || typeof this.strip.animate !== "function") {
      this.settle(track);
      return;
    }

    const steps = Array.from({ length: 18 }, (_, step) =>
      this.tracks[(index + step + 2) % this.tracks.length],
    );
    const stopped = this.neighbors(track);
    const cards = [...this.preview, ...steps, ...stopped].map((item) => this.card(item));
    this.strip.replaceChildren(...cards);
    this.empty.hidden = true;
    const animation = this.strip.animate(
      [
        { transform: this.center(1) },
        { transform: this.center(cards.length - 2) },
      ],
      { duration: 1850, easing: "cubic-bezier(.16,.74,.24,1)", fill: "forwards" },
    );
    await animation.finished;
    this.preview = stopped;
    this.strip.replaceChildren(...cards.slice(-3));
    this.strip.style.transform = this.center(1);
    animation.cancel();
    this.winner = track.name;
  }

  openPool() {
    const cards = this.tracks.map((track) => {
      const card = this.card(track, "li", true);
      if (track.name === this.winner) card.setAttribute("aria-current", "true");
      return card;
    });
    this.dialog.querySelector("ul").replaceChildren(...cards);
    this.dialog.querySelector("[data-empty-pool]").hidden = Boolean(cards.length);
    this.dialog.querySelector("h2").textContent = `当前抽图图池（${cards.length} 张）`;
    this.dialog.showModal();
  }
}
