import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { ModelsSettings } from "./models-settings";

describe("ModelsSettings", () => {
  it("shows every provider, connected ones by their last 4 characters, and the models grouped by provider", async () => {
    renderUI(<ModelsSettings />);
    const orgKeys = within(screen.getByRole("region", { name: "Providers" }));
    const anthropic = orgKeys.getByText("Anthropic", { selector: "p" }).closest("li")!;
    expect(within(anthropic).getByText(/••••4f2a/)).toBeInTheDocument();
    expect(within(anthropic).getByRole("button", { name: "Replace" })).toBeInTheDocument();
    const groq = orgKeys.getByText("Groq", { selector: "p" }).closest("li")!;
    expect(within(groq).getByRole("button", { name: "Add key" })).toBeInTheDocument();

    const models = screen.getByRole("region", { name: "Models" });
    expect(within(models).getByRole("region", { name: "OpenRouter" })).toHaveTextContent("$3 / $15 per M tokens");
  });

  it("the default model starts as BotDesk's pick; choosing one changes it for every bot without its own", async () => {
    const { user } = renderUI(<ModelsSettings />);
    const setting = within(screen.getByRole("region", { name: "Default model" }));
    expect(setting.getByRole("combobox")).toHaveTextContent("Let BotDesk pick");
    expect(setting.getByRole("status")).toHaveTextContent(/^Today that's Claude .+, picked from what's connected\.$/);

    await user.click(setting.getByRole("combobox"));
    await user.click(within(screen.getByRole("dialog")).getByPlaceholderText("Search models"));
    await user.paste("grok");
    await user.click(screen.getByRole("option", { name: /Grok 4.5/ }));
    expect(await setting.findByText(/Bots without a model of their own answer with .*Grok 4\.5\./)).toBeInTheDocument();
    expect(getStoreSnapshot().org.defaultModelId).toBe("openrouter:x-ai/grok-4.5");
  }, 15_000);

  it("says which default stopped working, and what bots use instead", async () => {
    await actions.setDefaultModel("openrouter:x-ai/grok-4.5");
    await actions.removeProviderKey("openrouter");
    renderUI(<ModelsSettings />);
    expect(screen.getByText(/The one you chose can't be used right now, so bots answer with Claude/)).toBeInTheDocument();
  });

  it("with nothing connected, says that bots can't answer and the two ways to fix it", async () => {
    for (const id of ["anthropic", "openai", "gemini", "openrouter", "custom-gpu-box"]) await actions.removeProviderKey(id);
    for (const id of ["dk_ali_pc", "dk_mini_pc"]) await actions.unlinkDesktop(id);
    renderUI(<ModelsSettings />);
    const setting = within(screen.getByRole("region", { name: "Default model" }));
    expect(setting.getByText(/There's no AI model to use yet, so bots can't answer/)).toBeInTheDocument();
    expect(setting.getByRole("link", { name: "use a plan you already have" })).toHaveAttribute("href", "/settings/local-agents");
  });

  it("says that bots can't search the web when no connected key can, and what fixes it", async () => {
    const note = () => screen.queryByText("Bots can't search the web with these keys.");
    const { unmount } = renderUI(<ModelsSettings />);
    expect(note()).not.toBeInTheDocument();
    unmount();

    for (const id of ["anthropic", "openai", "openrouter"]) await actions.removeProviderKey(id);
    renderUI(<ModelsSettings />); // Gemini is left, and a server of their own
    expect(note()!.parentElement).toHaveTextContent("Connect Brave Search, or add a key for Anthropic, OpenAI, or OpenRouter.");
    expect(screen.getByRole("link", { name: "Connect Brave Search" })).toHaveAttribute("href", "/apps");
  });

  it("filters models as you search", async () => {
    const { user } = renderUI(<ModelsSettings />);
    await user.type(screen.getByLabelText("Search models"), "opus");
    const models = screen.getByRole("region", { name: "Models" });
    expect(within(models).getByText("Claude Opus 5.5")).toBeInTheDocument();
    expect(within(models).queryByText("gpt-5.5")).not.toBeInTheDocument();
  });

  it("members see what's connected but can't add, replace or remove the org's keys, only their own", async () => {
    await actions.changeMemberRole("u_me", "member");
    renderUI(<ModelsSettings />);
    expect(screen.getByText(/Owners and admins add the organization's API keys\. Here's what's connected\./)).toBeInTheDocument();
    const orgKeys = within(screen.getByRole("region", { name: "Providers" }));
    for (const name of ["Add key", "Replace", "Remove", "Test", "Custom server"]) {
      expect(orgKeys.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    const setting = within(screen.getByRole("region", { name: "Default model" }));
    expect(setting.queryByRole("combobox")).not.toBeInTheDocument();
    expect(setting.getByText(/^Claude/)).toBeInTheDocument();
    const mine = within(screen.getByRole("region", { name: "My keys" }));
    expect((await mine.findAllByRole("button", { name: "Add your key" })).length).toBeGreaterThan(0);
  });
});
