/**
 * Calls `start` once the element is half in view (or fills half the screen) while the tab is
 * visible. Returns the clean-up. Without IntersectionObserver it starts at once.
 */
export function whenSeen(el: HTMLElement, start: () => void) {
  if (typeof IntersectionObserver !== "function") {
    start();
    return () => {};
  }
  let inView = false;
  const check = () => inView && document.visibilityState === "visible" && start();
  const observer = new IntersectionObserver(
    ([entry]) => {
      inView = entry.intersectionRatio >= 0.5 || entry.intersectionRect.height >= window.innerHeight * 0.5;
      check();
    },
    { threshold: [0, 0.25, 0.5, 0.75, 1] },
  );
  observer.observe(el);
  document.addEventListener("visibilitychange", check);
  return () => {
    observer.disconnect();
    document.removeEventListener("visibilitychange", check);
  };
}
