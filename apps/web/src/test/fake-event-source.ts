/** Stands in for the browser's EventSource, so tests can play a chat's live updates. */
export class FakeEventSource {
  static last: FakeEventSource | null = null;
  /** Event ids grow, as on the API. A test can pass its own `id`. */
  static nextId = 1;
  readonly listeners = new Map<string, (event: MessageEvent<string>) => void>();
  closed = false;
  constructor(
    readonly url: string,
    readonly init?: EventSourceInit,
  ) {
    FakeEventSource.last = this;
  }
  addEventListener(kind: string, listener: (event: MessageEvent<string>) => void) {
    this.listeners.set(kind, listener);
  }
  close() {
    this.closed = true;
  }
  emit(kind: string, event: Record<string, unknown>) {
    const data = JSON.stringify({ id: FakeEventSource.nextId++, threadId: "t1", createdAt: "2026-11-12T09:00:01Z", runId: null, kind, ...event });
    this.listeners.get(kind)?.(new MessageEvent(kind, { data }));
  }
}
