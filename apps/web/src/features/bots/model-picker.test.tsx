import { act, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { ModelPicker } from "./model-picker";

describe("ModelPicker", () => {
  it("lists the connected providers' models in groups, searchable, and picks one", async () => {
    const onChange = vi.fn();
    const { user } = renderUI(<ModelPicker id="m" value="" onChange={onChange} />);
    await user.click(screen.getByRole("combobox"));
    expect(screen.getByRole("group", { name: "Anthropic" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "OpenRouter" })).toBeInTheDocument();

    // Paste, not type: each keystroke re-filters every model, which is slow in jsdom under load.
    await user.click(screen.getByPlaceholderText("Search models"));
    await user.paste("grok");
    expect(screen.queryByRole("option", { name: /Claude Opus/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: /Grok 4.5/ }));
    expect(onChange).toHaveBeenCalledWith("openrouter:x-ai/grok-4.5");
  }, 15_000); // a big Radix popover + cmdk list; 5s isn't enough when the machine is busy

  it("says what the organization's default is today", async () => {
    renderUI(<ModelPicker id="m" value="" onChange={() => {}} />);
    expect(screen.getByRole("combobox")).toHaveTextContent(/^Organization default · Claude/);
    await act(() => actions.setDefaultModel("openrouter:x-ai/grok-4.5"));
    expect(screen.getByRole("combobox")).toHaveTextContent(/^Organization default · .*Grok 4\.5/);
  });

  it("points to Models & keys when no provider is connected and no computer is linked", async () => {
    for (const id of ["anthropic", "openai", "gemini", "openrouter", "custom-gpu-box"]) await actions.removeProviderKey(id);
    for (const id of ["dk_ali_pc", "dk_mini_pc"]) await actions.unlinkDesktop(id);
    renderUI(<ModelPicker id="m" value="" onChange={() => {}} />);
    expect(screen.getByRole("link", { name: "Add a key in Models & keys" })).toHaveAttribute("href", "/settings/models");
    expect(screen.getByRole("link", { name: /use your own Claude Code/i })).toHaveAttribute("href", "/settings/local-agents");
  });
});

describe("ModelPicker and local agents (ADR 0033)", () => {
  it("offers the tools on your computer as their own group, last", async () => {
    const onChange = vi.fn();
    const { user } = renderUI(<ModelPicker id="m" value="" onChange={onChange} />);
    await user.click(screen.getByRole("combobox"));
    expect(screen.getAllByRole("group").at(-1)).toBe(screen.getByRole("group", { name: "On your computer" }));
    expect(screen.getByRole("option", { name: /Codex · GPT-6\.1 Sol/ }).querySelector("[data-agent-logo]")).toHaveAttribute("data-agent-logo", "codex");
    // With a desktop, there's nothing to set up.
    expect(screen.queryByRole("link", { name: /use your own Claude Code/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole("option", { name: /Claude Code · Sonnet/ }));
    expect(onChange).toHaveBeenCalledWith("desktop:claude-code/sonnet");
  }, 15_000);

  it("once one is chosen, says whose computer runs it and that the backup covers everyone else", () => {
    renderUI(<ModelPicker id="m" value="desktop:claude-code/sonnet" onChange={() => {}} />);
    const note = screen.getByText("Runs on the computer of whoever asks. Set a backup model for everyone else.");
    expect(screen.getByRole("combobox")).toHaveTextContent("Claude Code · Sonnet");
    expect(screen.getByRole("combobox").getAttribute("aria-describedby")).toContain(note.id);
  });

  it("without a linked computer, one quiet item points to Local agents, and a chosen tool still reads by name", async () => {
    for (const id of ["dk_ali_pc", "dk_mini_pc"]) await actions.unlinkDesktop(id);
    const { user } = renderUI(<ModelPicker id="m" value="desktop:claude-code/sonnet" onChange={() => {}} />);
    expect(screen.getByRole("combobox")).toHaveTextContent("Claude Code · sonnet");
    await user.click(screen.getByRole("combobox"));
    expect(screen.queryByRole("group", { name: "On your computer" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /use your own Claude Code, Codex/i })).toHaveAttribute("href", "/settings/local-agents");
  }, 15_000);

  it("a backup model can't be a local agent: the backup runs when no computer can", async () => {
    const { user } = renderUI(<ModelPicker id="m" value="" onChange={() => {}} emptyLabel="No backup" allowLocalAgents={false} />);
    await user.click(screen.getByRole("combobox"));
    expect(screen.queryByRole("group", { name: "On your computer" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Claude Code · Sonnet/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /use your own Claude Code/i })).not.toBeInTheDocument();
  }, 15_000);
});

describe("ModelPicker when the models don't load", () => {
  const api = withFakeApi();

  it("says that, with Try again, instead of saying that there's no model", async () => {
    api.routes["GET /api/v1/orgs/o1/models"] = { status: 503, body: { detail: "Down for a moment." } };
    const { user } = renderUI(<ModelPicker id="m" value="" onChange={() => {}} />);
    await act(signInOnApi);
    expect(await screen.findByText("The models didn't load.")).toBeInTheDocument();
    expect(screen.queryByText(/no AI model to use yet/)).not.toBeInTheDocument();

    api.routes["GET /api/v1/orgs/o1/models?refresh=true"] = { status: 200, body: { models: [], errors: [], default: null } };
    await user.click(screen.getByRole("button", { name: "Try again to load the models" }));
    expect(await screen.findByText(/no AI model to use yet/)).toBeInTheDocument();
  });
});
