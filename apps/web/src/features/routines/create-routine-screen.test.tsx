import { screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { CreateRoutineScreen } from "./create-routine-screen";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/routines/new" }));

it("starts from the job you want repeated: its bot, a name and what you asked", () => {
  renderUI(<CreateRoutineScreen prefill={{ botId: "b_talent", name: "Shortlist candidates", instructions: "Shortlist this week's candidates" }} />);
  expect(screen.getByLabelText("Name")).toHaveValue("Shortlist candidates");
  expect(screen.getByRole("combobox", { name: "Who runs it" })).toHaveTextContent("Talent Scout");
  expect(screen.getByLabelText("What it does")).toHaveValue("Shortlist this week's candidates");
});
