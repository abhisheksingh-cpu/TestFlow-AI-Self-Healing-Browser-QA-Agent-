"use client";

import { useEffect, useRef } from "react";

/**
 * A non-interactive floating cursor companion. It follows pointer movement with
 * a soft lag, then idles with a small autonomous orbit. It never intercepts clicks.
 */
export default function FlowCursor() {
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;

    let pointerX = window.innerWidth * 0.72;
    let pointerY = window.innerHeight * 0.62;
    let x = pointerX + 22;
    let y = pointerY + 24;
    let lastMove = performance.now();
    let frame = 0;
    let active = false;

    const onPointerMove = (event: PointerEvent) => {
      pointerX = event.clientX;
      pointerY = event.clientY;
      lastMove = performance.now();
      active = true;
      root.dataset.mood = "curious";
    };
    const onPointerDown = () => {
      root.dataset.mood = "click";
      window.setTimeout(() => {
        if (performance.now() - lastMove > 500) root.dataset.mood = "idle";
      }, 280);
    };

    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("pointerdown", onPointerDown, { passive: true });

    const animate = (now: number) => {
      const idle = now - lastMove > 1400;
      const orbit = idle ? Math.sin(now / 850) * 8 : 0;
      const bob = idle ? Math.cos(now / 620) * 7 : 0;
      const offsetX = active ? 23 : 28;
      const offsetY = active ? 27 : 24;
      const targetX = Math.min(window.innerWidth - 30, Math.max(24, pointerX + offsetX + orbit));
      const targetY = Math.min(window.innerHeight - 34, Math.max(28, pointerY + offsetY + bob));
      x += (targetX - x) * 0.095;
      y += (targetY - y) * 0.095;
      if (root) {
        root.style.transform = `translate3d(${x}px, ${y}px, 0)`;
        root.style.setProperty("--flow-tilt", `${Math.max(-12, Math.min(12, (targetX - x) * 0.8))}deg`);
        if (idle && root.dataset.mood !== "working") root.dataset.mood = "idle";
        else if (!idle && root.dataset.mood === "idle") root.dataset.mood = "curious";
      }
      frame = window.requestAnimationFrame(animate);
    };
    frame = window.requestAnimationFrame(animate);

    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerdown", onPointerDown);
    };
  }, []);

  return (
    <div ref={rootRef} className="flow-cursor" data-mood="idle" aria-hidden="true">
      <span className="flow-cursor-shadow" />
      <span className="flow-cursor-body">
        <span className="flow-cursor-shine" />
        <span className="flow-cursor-eye flow-cursor-eye-left" />
        <span className="flow-cursor-eye flow-cursor-eye-right" />
        <span className="flow-cursor-mouth" />
        <span className="flow-cursor-hand flow-cursor-hand-left" />
        <span className="flow-cursor-hand flow-cursor-hand-right" />
      </span>
    </div>
  );
}
