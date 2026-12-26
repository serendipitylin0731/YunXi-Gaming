"use strict";

(() => {
  const layer = document.getElementById("track-background-lines");
  if (!layer) return;

  // The moving lights and their lanes share a coordinate system, even after resizing.
  const lanes = [
    "M-80 408 Q470 358 752 130 T1660 -180",
    "M-80 430 Q495 366 772 131 T1660 -180",
    "M-80 482 Q547 388 813 136 T1660 -180",
    "M-80 930 C354 408 1122 814 1680 120",
    "M-80 992 C338 413 1133 831 1680 150",
    "M-80 1026 C332 415 1140 841 1680 166",
    "M310 1070 C671 687 1245 1024 1680 434",
    "M510 1070 C850 736 1282 1086 1680 456",
    "M590 1070 C920 760 1304 1116 1680 465",
  ];
  layer.innerHTML = `
    <svg width="1600" height="1000" fill="none" stroke="currentColor" focusable="false">
      ${lanes.map((path) => `<path d="${path}" />`).join("")}
    </svg>`;
  if (!window.ResizeObserver || typeof layer.animate !== "function") return;
  new ResizeObserver(([entry]) => {
    const { width, height } = entry.contentRect;
    layer.style.setProperty("--scale", Math.max(width / 1600, height / 1000));
  }).observe(layer.parentElement);

  // Sample each curve once. Only transforms animate so the SVG stays static.
  function createLight(path) {
    const distance = path.getTotalLength();
    const steps = Math.ceil(distance / 36);
    const points = Array.from({ length: steps + 1 }, (_, i) =>
      path.getPointAtLength(distance * i / steps),
    );
    const keyframes = points.map(({ x, y }, i) => {
      const a = points[Math.max(0, i - 1)];
      const b = points[Math.min(steps, i + 1)];
      const angle = Math.atan2(b.y - a.y, b.x - a.x);
      return { transform: `translate(${x}px, ${y}px) rotate(${angle}rad)` };
    });
    const dot = document.createElement("span");
    layer.append(dot);
    const duration = 6000 + Math.random() * 6000;
    return dot.animate(keyframes, {
      duration,
      delay: -Math.random() * duration,
      iterations: Infinity,
    });
  }

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let lights;
  function sync() {
    if (document.hidden || reducedMotion.matches) {
      lights?.forEach((light) => light.pause());
    } else if (lights) {
      lights.forEach((light) => light.play());
    } else {
      const edges = layer.querySelectorAll("path:not(:nth-child(3n + 2))");
      lights = Array.from(edges, createLight);
    }
  }

  reducedMotion.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  sync();
})();
