/**
 * A headline's full stop, drawn as the logo's online light. Screen readers and copy-paste
 * still get the real ".".
 */
export function OnlineStop() {
  return (
    <>
      <span className="sr-only">.</span>
      <span aria-hidden className="site-stop" />
    </>
  );
}
