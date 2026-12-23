/*
 * Whether a turn's agent does nothing but wait for a person or a teammate (contract, "Waiting and
 * resuming"). Such a turn doesn't use a working place, its time limit stands still, and the server may
 * ask to park it. A command still running next to the question counts as work, and so does an agent that
 * was told "not done yet" and does something else meanwhile.
 */
import type { WaitingFor } from "./types";

export class TurnWaits {
  /** The agent does nothing but wait now. */
  only = false;
  /** Questions a person still has to answer, by request id. The agent stands still for each. */
  private readonly questions = new Set<string>();
  /** Calls of the bot's tools that aren't done, and what for. */
  private readonly calls = new Map<string, WaitingFor>();
  /** The calls the agent stands still for. */
  private readonly held = new Set<string>();
  /** Steps of the agent that are still running. */
  private readonly steps = new Set<string>();

  constructor(private readonly onChange: () => void) {}

  question(requestId: string, open: boolean): void {
    if (open) this.questions.add(requestId);
    else this.questions.delete(requestId);
    this.update();
  }

  /** What a call waits for; null once it's done. */
  call(callId: string, waitingFor: WaitingFor | null): void {
    if (waitingFor) this.calls.set(callId, waitingFor);
    else this.calls.delete(callId);
    this.update();
  }

  hold(callId: string, on: boolean): void {
    if (on) this.held.add(callId);
    else this.held.delete(callId);
    this.update();
  }

  step(id: string, running: boolean): void {
    if (running) this.steps.add(id);
    else this.steps.delete(id);
    this.update();
  }

  private update(): void {
    const calls = [...this.held].map((id) => this.calls.get(id));
    const waits = this.questions.size > 0 || calls.length > 0;
    const works = calls.some((what) => what !== "approval" && what !== "teammate") || [...this.steps].some((id) => !this.asksAbout(id));
    const only = waits && !works;
    if (only === this.only) return;
    this.only = only;
    this.onChange();
  }

  /** A step whose question is open hasn't begun. The adapters name a question after its step, sometimes with a suffix. */
  private asksAbout(stepId: string): boolean {
    return [...this.questions].some((question) => question === stepId || question.startsWith(`${stepId}#`) || question.startsWith(`${stepId}:`));
  }
}
