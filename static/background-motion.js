"use strict";

(() => {
  const lines = document.getElementById("track-background-lines");
  if (!lines || typeof lines.animate !== "function") return;

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const compact = window.matchMedia("(max-width: 620px)");
  const randomBetween = (min, max) => min + Math.random() * (max - min);

  function move(dot, initial = false) {
    const radius = Math.hypot(window.innerWidth, window.innerHeight) / 2;
    const center = lines.clientWidth / 2;
    const gap = parseFloat(getComputedStyle(lines).getPropertyValue("--track-line-gap"));
    const firstLine = Math.ceil((center - radius * 0.34) / gap);
    const lastLine = Math.floor((center + radius * 0.88) / gap);
    const line = Math.floor(randomBetween(firstLine, lastLine + 1));
    dot.style.top = `${line * gap}px`;

    const start = center + radius * randomBetween(-0.95, 0.35);
    const end = start + radius * randomBetween(0.4, 0.95);
    const brightness = randomBetween(0.55, 0.95);
    const duration = randomBetween(2000, 4200);
    const animation = dot.animate(
      [
        { transform: `translateX(${start}px)`, opacity: 0 },
        { offset: 0.2, opacity: brightness },
        { offset: 0.76, opacity: brightness },
        { transform: `translateX(${end}px)`, opacity: 0 },
      ],
      {
        duration,
        delay: initial ? -randomBetween(0, duration * 0.82) : randomBetween(180, 1350),
      },
    );
    animation.onfinish = () => move(dot);
  }

  function sync() {
    for (const dot of lines.children) {
      for (const animation of dot.getAnimations()) animation.cancel();
    }
    lines.replaceChildren();
    if (reducedMotion.matches || document.hidden) return;

    const count = compact.matches ? 7 : 12;
    for (let i = 0; i < count; i++) {
      const dot = document.createElement("span");
      dot.className = "track-background-dot";
      lines.append(dot);
      move(dot, true);
    }
  }

  reducedMotion.addEventListener("change", sync);
  compact.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  sync();
})();
