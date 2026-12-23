/** "Thinking", with the breathing light from the logo, as the app shows it (features/threads/thinking-indicator.tsx). */
export function Thinking() {
  return (
    <p className="flex h-8 items-center gap-2.5 pl-1">
      <span className="thinking-orb" aria-hidden />
      <span className="thinking-shimmer text-sm font-medium">Thinking</span>
    </p>
  );
}
