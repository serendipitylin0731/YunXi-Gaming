"use strict";

class TrackReel {
  constructor(element, poolButton) {
    this.strip = element.querySelector(".reel-strip");
    this.cover = element.querySelector("template").content.firstElementChild;
    this.empty = element.querySelector(".reel-empty");
    this.dialog = document.getElementById("reel-pool");
    this.tracks = [];
    this.preview = [];
    this.winner = "";
    if (this.dialog && poolButton) {
      poolButton.dataset.openDialog = this.dialog.id;
      poolButton.setAttribute("aria-controls", this.dialog.id);
      poolButton.setAttribute("aria-haspopup", "dialog");
      poolButton.hidden = false;
      poolButton.addEventListener("click", () => this.renderPool());
    }
  }

  update(tracks, keepPreview = false) {
    // Keep the shuffled order when a draw removes a track from the pool.
    if (keepPreview) {
      const names = new Set(tracks.map((track) => track.name));
      this.tracks = this.tracks.filter((track) => names.has(track.name));
      if (this.tracks.length === tracks.length) return;
    }
    this.tracks = tracks.slice();
    for (let i = this.tracks.length - 1; i > 0; i--) {
      const j = randomIndex(i + 1);
      [this.tracks[i], this.tracks[j]] = [this.tracks[j], this.tracks[i]];
    }
    if (keepPreview) return;
    this.winner = "";
    this.show(null);
  }

  neighbors(track) {
    if (!track) return [this.tracks.at(-1), null, this.tracks[0]];
    if (!this.tracks.length) return [null, track, null];
    const index = this.tracks.findIndex(({ name }) => name === track.name);
    const size = this.tracks.length;
    return [
      this.tracks[(index - 1 + size) % size],
      track,
      this.tracks[(index + 1) % size],
    ];
  }

  center(index) {
    return `translateY(calc((100% - var(--reel-card-height)) / 2 - ${index} * (var(--reel-card-height) + var(--reel-gap))))`;
  }

  card(track, inPool = false) {
    const card = document.createElement(inPool ? "li" : "div");
    card.className = "reel-card";
    if (!track) return card;
    const image = document.createElement("img");
    image.src = track.image;
    image.alt = "";
    image.decoding = "async";
    if (inPool) image.loading = "lazy";
    const caption = document.createElement("div");
    caption.className = "reel-caption";
    const name = document.createElement("strong");
    name.textContent = track.name;
    const stars = document.createElement("span");
    stars.className = "reel-stars";
    stars.setAttribute("role", "img");
    stars.setAttribute("aria-label", `${track.stars} 星`);
    for (let i = 0; i < track.stars; i++) {
      const icon = document.createElement("span");
      icon.className = "reel-star";
      stars.append(icon);
    }
    caption.append(name, stars);
    card.append(image, caption);
    return card;
  }

  previewCards(tracks) {
    return tracks.map((track, index) => {
      if (index === 1 && !track) return this.cover.cloneNode(true);
      const card = this.card(track);
      card.classList.toggle("reel-preview", index !== 1);
      return card;
    });
  }

  show(track) {
    this.preview = this.neighbors(track);
    this.strip.replaceChildren(...this.previewCards(this.preview));
    this.strip.style.transform = this.center(1);
    this.empty.hidden = Boolean(track || this.tracks.length);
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
    const finalCards = this.previewCards(stopped);
    const cards = [
      ...finalCards,
      ...steps.map((track) => this.card(track)),
      ...this.previewCards(this.preview),
    ];
    this.strip.replaceChildren(...cards);
    this.empty.hidden = true;
    const animation = this.strip.animate(
      [
        { transform: this.center(cards.length - 2) },
        { transform: this.center(1) },
      ],
      { duration: 1850, easing: "cubic-bezier(.16,.74,.24,1)", fill: "forwards" },
    );
    await animation.finished;
    this.preview = stopped;
    this.strip.replaceChildren(...finalCards);
    this.strip.style.transform = this.center(1);
    animation.cancel();
    this.winner = track.name;
  }

  renderPool() {
    const cards = this.tracks.map((track) => {
      const card = this.card(track, true);
      if (track.name === this.winner) card.setAttribute("aria-current", "true");
      return card;
    });
    this.dialog.querySelector("ul").replaceChildren(...cards);
    this.dialog.querySelector(".form-dialog-body").scrollTop = 0;
    this.dialog.querySelector("[data-empty-pool]").hidden = Boolean(cards.length);
    this.dialog.querySelector("h2").textContent = `当前抽图图池（${cards.length} 张）`;
  }
}
