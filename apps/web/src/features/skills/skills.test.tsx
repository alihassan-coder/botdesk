import { act, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { BotSkills } from "./bot-skills";
import { SkillsScreen } from "./skills-screen";

describe("Skills in the demo", () => {
  it("a bot's Skills tab switches the library's skills on and off for it", async () => {
    const bot = getStoreSnapshot().bots.find((b) => b.id === "b_inbox")!;
    const { user } = renderUI(<BotSkills bot={bot} />);

    const replies = await screen.findByRole("switch", { name: "Switch off email-replies for Inbox Manager" });
    expect(replies).toBeChecked();
    const triage = screen.getByRole("switch", { name: "Switch on bug-triage for Inbox Manager" });
    await user.click(triage);
    expect(screen.getByRole("switch", { name: "Switch off bug-triage for Inbox Manager" })).toBeChecked();
    expect(getStoreSnapshot().skills.items.find((s) => s.name === "bug-triage")?.botIds).toContain("b_inbox");
  });

  it("the library lists each skill; writing one opens it with its bots", async () => {
    const { user } = renderUI(<SkillsScreen />);
    expect(await screen.findByRole("button", { name: /email-replies/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /bug-triage/ })).toHaveTextContent("skills.sh · acme-labs/agent-skills");

    await user.click(screen.getByRole("button", { name: "New skill" }));
    const dialog = screen.getByRole("dialog", { name: "New skill" });
    await user.type(within(dialog).getByLabelText("Name"), "Weekly Report");
    expect(within(dialog).getByLabelText("Name")).toHaveValue("weekly-report");
    await user.type(within(dialog).getByLabelText("When to use it"), "How we write the weekly report.");
    await user.type(within(dialog).getByLabelText("Instructions"), "Three bullets, then numbers.");
    await user.click(within(dialog).getByRole("button", { name: "Save skill" }));

    const sheet = await screen.findByRole("dialog", { name: "weekly-report" });
    expect(within(sheet).getByText("Three bullets, then numbers.")).toBeInTheDocument();
    expect(within(sheet).getByRole("switch", { name: "Switch on for Inbox Manager" })).not.toBeChecked();
  });

  it("skills.sh says plainly that it needs the API in the demo", async () => {
    const { user } = renderUI(<SkillsScreen />);
    await user.click(await screen.findByRole("button", { name: "Find on skills.sh" }));
    await user.type(screen.getByRole("searchbox", { name: "Search skills.sh" }), "seo");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText(/works when BotDesk is connected to its API/)).toBeInTheDocument();
  });
});

describe("Skills on a reload", () => {
  const api = withFakeApi();

  it("load once the session is back: the page is there before it", async () => {
    api.routes["GET /api/v1/orgs/o1/skills"] = { status: 200, body: [] };
    renderUI(<SkillsScreen />);
    await act(signInOnApi);
    expect(await screen.findByText("No skills yet")).toBeInTheDocument();
  });
});
