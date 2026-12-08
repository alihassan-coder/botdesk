/** Moves a task dot along a line in 600ms, easing out like the line's own drawing. Returns a cancel. */
export function flyDot(
  path: SVGPathElement | null | undefined,
  dot: SVGGElement | null | undefined,
  delay: number,
  onMove: (point: { x: number; y: number }) => void,
): () => void {
  if (!path || !dot || typeof path.getTotalLength !== "function" || typeof requestAnimationFrame !== "function") return () => {};
  const length = path.getTotalLength();
  let frame = 0;
  const timer = window.setTimeout(() => {
    const start = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / 600);
      const { x, y } = path.getPointAtLength(length * (1 - (1 - p) ** 4));
      dot.setAttribute("transform", `translate(${x} ${y})`);
      dot.setAttribute("opacity", p < 1 ? "1" : "0");
      onMove({ x, y });
      if (p < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
  }, delay);
  return () => {
    clearTimeout(timer);
    cancelAnimationFrame(frame);
    dot.setAttribute("opacity", "0");
  };
}
