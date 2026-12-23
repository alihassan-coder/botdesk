import { useEffect, useState } from "react";
import { LAST_STEP, nextStep, STAY, STEP, type Decision, type Step } from "./job-story";

/** The sample job's place in its story. It opens finished, so the page never waits for a script. */
export function useJobStory() {
  const [step, setStep] = useState<Step>(LAST_STEP);
  const [decision, setDecision] = useState<Decision>("approved");
  /** Counts the plays: 0 is the finished job the page opens on. */
  const [plays, setPlays] = useState(0);

  useEffect(() => {
    const next = nextStep(step, decision);
    if (next === null) return;
    const timer = setTimeout(() => setStep(next), STAY[step] ?? 1000);
    return () => clearTimeout(timer);
  }, [step, decision, plays]);

  return {
    step,
    decision,
    plays,
    play() {
      setDecision(null);
      setStep(STEP.asked);
      setPlays((n) => n + 1);
    },
    decide(choice: "approved" | "denied") {
      setDecision(choice);
      setStep(STEP.decided);
    },
  };
}
