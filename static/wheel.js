"use strict";

class TrackWheel {
  constructor(canvas, zoomButton) {
    this.canvas = canvas;
    this.angle = 0;
    this.names = [];
    this.winner = "";
    this.animation = null;
    this.dialog = document.getElementById("wheel-dialog");
    if (zoomButton && typeof this.dialog?.showModal === "function") {
      zoomButton.hidden = false;
      zoomButton.addEventListener("click", () => this.zoom());
    }
  }

  update(names) {
    this.names = names;
    this.angle = 0;
    this.winner = "";
    this.canvas.style.transform = "rotate(0deg)";
    this.paint(this.canvas);
  }

  paint(canvas) {
    const context = canvas.getContext("2d");
    const center = canvas.width / 2;
    const radius = center * 0.96;
    const count = Math.max(1, this.names.length);
    const size = (2 * Math.PI) / count;
    const colors = ["#a6bad1", "#415b7c", "#c5d2e2", "#4d6584", "#a5aec1"];
    const fontSize = Math.min(45, radius * size * 0.53);

    context.clearRect(0, 0, canvas.width, canvas.height);
    context.save();
    context.translate(center, center);
    context.rotate(-Math.PI / 2);
    context.font = `600 ${fontSize}px system-ui, sans-serif`;
    context.textBaseline = "middle";
    for (let i = 0; i < count; i++) {
      const name = this.names[i];
      const selected = name && name === this.winner;
      const colorIndex =
        count > 2 && count % 2 && i === count - 1 ? 4 : i % colors.length;
      context.fillStyle = selected ? "#e1eaf6" : colors[colorIndex];
      context.strokeStyle = "#263e5c";
      context.lineWidth = 2;
      context.beginPath();
      context.moveTo(0, 0);
      context.arc(0, 0, radius, -size / 2, size / 2);
      context.closePath();
      context.fill();
      context.stroke();

      context.save();
      const flip = i > count / 2;
      if (flip) context.rotate(Math.PI);
      context.fillStyle =
        selected || colorIndex % 2 === 0 ? "#1b304b" : "#f3f7fc";
      context.textAlign = flip ? "left" : "right";
      context.fillText(
        name || "无可抽赛道",
        (flip ? -1 : 1) * radius * 0.89,
        0,
        radius * 0.43,
      );
      context.restore();
      context.rotate(size);
    }
    context.restore();
    context.lineWidth = radius * 0.025;
    context.strokeStyle = "#8299b7";
    context.beginPath();
    context.arc(center, center, radius, 0, 2 * Math.PI);
    context.stroke();
    context.fillStyle = "#2b405c";
    context.beginPath();
    context.arc(center, center, radius * 0.185, 0, 2 * Math.PI);
    context.fill();
  }

  async land(winner, animate) {
    const index = this.names.indexOf(winner);
    if (index < 0) return;
    const target = (360 - (index * 360) / this.names.length) % 360;
    const gap = (target - this.angle + 360) % 360;
    if (animate) {
      this.animation = this.canvas.animate(
        [
          { transform: `rotate(${this.angle}deg)` },
          { transform: `rotate(${this.angle + 1440 + gap}deg)` },
        ],
        {
          duration: 1700,
          easing: "cubic-bezier(.13,.65,.19,1)",
          fill: "forwards",
        },
      );
      await this.animation.finished;
    }
    this.angle = target;
    this.winner = winner;
    this.canvas.style.transform = `rotate(${target}deg)`;
    this.animation?.cancel();
    this.animation = null;
    this.paint(this.canvas);
  }

  zoom() {
    const canvas = this.dialog.querySelector("canvas");
    canvas.style.transform = `rotate(${this.angle}deg)`;
    this.paint(canvas);
    const list = this.dialog.querySelector("ol");
    const names = this.names.map((name) => {
      const item = document.createElement("li");
      item.textContent = name;
      if (name === this.winner) item.setAttribute("aria-current", "true");
      return item;
    });
    list.replaceChildren(...names);
    this.dialog.querySelector("h3").textContent =
      `盘面赛道（${names.length} 张）`;
    this.dialog.showModal();
  }
}
