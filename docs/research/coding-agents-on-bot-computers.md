# Coding agents on bot computers

> Researched 2026-12-03 from first-party sources only (vendor docs, source repositories, licence files, terms pages). Every claim links to the page it came from. These tools ship new versions every week, so check the version numbers before building.
> Question: how can a BotDesk bot install a coding agent (Claude Code, Codex, OpenCode, Goose…) on its cloud computer ([ADR 0020](../adr/0020-cloud-computers-for-bots.md)), give it a complex coding task, and do that safely?
> "Not verified" marks things the pages read did not settle. They need a spike on a real Orgo computer.

## TL;DR

- **This is technically easy.** Every serious coding agent now has a documented headless mode that takes a task, works in a folder, and streams JSON events: `claude -p --output-format stream-json`, `codex exec --json`, `opencode run --format json`, `goose run --output-format stream-json`. BotDesk's job is to start the agent in the background (Orgo's shell stops at 300 s), read its event file, and show progress and the result in the chat.
- **Claude Code may be run inside BotDesk with each organization's own key.** Anthropic's legal page has a section on offering Claude Code in your products. Its conditions are: the binary is not modified, each end user brings their own Anthropic key (or Bedrock, Vertex or Foundry credentials), and nobody resells the usage ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). That matches BotDesk's bring-your-own-key, no-paid-plans model. **Subscription logins stay off**, as found earlier: BotDesk must not offer claude.ai login or hold claude.ai tokens. API keys (or cloud provider credentials) are the supported path ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)).
- **The main new risk is that the inner agent acts without BotDesk's per-command approvals.** Inside one coding task it can run hundreds of commands, and the repository it reads can try to steer it (prompt injection). In headless mode Claude Code even runs a repository's own hooks and `.mcp.json` servers unless you switch that off ([permissions](https://code.claude.com/docs/en/permissions)). So the safety has to come from bounds set **before** the task starts. The person approves the bounds once, and the result comes back as a diff they review. The bounds are: one folder, a sandbox with a network allowlist, no push rights, a cost cap, a time cap, a key that can only pay for this, and taint on everything that comes back.
- **Pick the agent by the organization's provider.** Only Claude Code covers Anthropic keys, and it has the most complete headless contract: a turn cap, a USD cap, deny rules, an OS sandbox and controls for untrusted folders. It is proprietary, though. **Goose** (Apache-2.0, now at the Linux Foundation) documents keys for Anthropic, OpenAI, Groq and OpenRouter, so it is the best open-source "any provider" choice. **Codex** (Apache-2.0) fits OpenAI keys.
- **Recommendation:** a core `coding` plugin for cloud bots, modelled on handoffs ([ADR 0014](../adr/0014-handoffs-and-tasks.md)). The bot hands a coding task to "the coding agent on my computer", the run pauses, a card updates live, and the bot resumes with the result. Starting a task is risk class `spend`, so a person always approves it, even under Autonomous. Build Claude Code and Goose adapters first.

---

## 1. Where this fits in BotDesk today

- A cloud bot already has `computer.inspect` (read-only, never asks), `computer.run` (any command, up to 300 s, `write-external` with open egress) and `computer.start_app` (a long-running Orgo service with logs) ([backend guide, Cloud computers](../backend/README.md#cloud-computers)). The computer is Linux, 2 vCPU, 8 GB, and stops after 20 idle minutes ([ADR 0020](../adr/0020-cloud-computers-for-bots.md)).
- Orgo's shell call ends after at most 300 s (`POST /computers/{id}/bash`). Orgo "apps" are commands kept running by supervisord: they run as root by default, load `/root/.env`, accept `secret_env` values that are never returned, keep the last 1,000 log lines, and **start again at boot** ([docs/research/orgo-api.md](orgo-api.md)).
- A BotDesk run has limits on steps (default 25), time, tokens and cost ([ADR 0004](../adr/0004-agent-runtime-and-safety.md)). A real coding job ("fix this bug and make the tests pass") often needs more steps than that. Handing it to a dedicated coding agent removes that ceiling, but it also takes away BotDesk's per-command approval.
- The architecture already plans for this. One option is "Claude Code/Codex … **inside a bot's own computer**, where single-user is exactly right" ([architecture high-level §subagents](../architecture/high-level.md)). The other is roadmap item 10, "run Claude Code / Codex / dsh as a sub-agent inside a bot computer" (same file).

---

## 2. Claude Code headless

### 2.1 Install on Linux

- Native installer: `curl -fsSL https://claude.ai/install.sh | bash`. You can pin a version: `… | bash -s 2.1.89`. There are also signed apt, dnf and apk repositories, with a `stable` channel about a week behind `latest` ([setup](https://code.claude.com/docs/en/setup)).
- npm also works: `npm install -g @anthropic-ai/claude-code@latest` (Node.js 22+). It installs the same native binary, which does not use Node at runtime ([setup](https://code.claude.com/docs/en/setup)).
- Requirements: Ubuntu 20.04+, Debian 10+ or Alpine 3.19+, 4 GB+ RAM, x64 or ARM64 ([setup](https://code.claude.com/docs/en/setup)). BotDesk's 8 GB Orgo computer is enough.
- Auto-update is on for native installs. `DISABLE_AUTOUPDATER=1` stops the background check, and `DISABLE_UPDATES` blocks every update path. Release manifests are GPG-signed from 2.1.89, and the Linux binaries can be checked against them ([setup](https://code.claude.com/docs/en/setup)). For BotDesk: pin a version, check the manifest, turn updates off, and move the pin on purpose.

### 2.2 Print mode and output

- `claude -p "<task>"` runs once without the interface and exits: 0 on success, non-zero on failure. Failures inside the run (missing auth, for example) are printed as the result on stdout ([headless](https://code.claude.com/docs/en/headless)).
- `--output-format text | json | stream-json`. `json` has the text in `result`, plus `session_id`, usage, `total_cost_usd` and a cost breakdown per model. `stream-json` (with `--verbose`) is newline-delimited events: a `system/init` event (model, tools, MCP servers), assistant and user messages with `tool_use`/`tool_result` blocks, `system/api_retry` events, and a final `result` message. `--include-partial-messages` adds token deltas ([headless](https://code.claude.com/docs/en/headless)).
- `--json-schema '<schema>'` returns validated `structured_output` (print mode only) ([CLI reference](https://code.claude.com/docs/en/cli-reference)). BotDesk could use it to ask for a fixed final report (summary, files changed, tests run).
- **`--bare`** skips the auto-discovery of hooks, skills, commands, subagents, MCP servers, auto memory and CLAUDE.md. It never reads OAuth or the keychain, and it turns off background commands. Anthropic recommends it for scripted calls and says it will become the default for `-p` ([headless](https://code.claude.com/docs/en/headless)).
- Stopping: SIGTERM exits with 143 and leaves the turn unfinished. SIGINT ends the turn first ([headless](https://code.claude.com/docs/en/headless)). A BotDesk Stop should send SIGINT, wait, then send SIGTERM.

### 2.3 Turn, cost and time limits

- `--max-turns N` caps agentic turns. There is no limit by default ([CLI reference](https://code.claude.com/docs/en/cli-reference)).
- `--max-budget-usd X` stops the run when the estimated spend reaches X. The estimate is computed on the client, the run can go past the cap, and Anthropic says to leave headroom ([CLI reference](https://code.claude.com/docs/en/cli-reference)). In the Agent SDK a run stopped this way ends with subtype `error_max_budget_usd` ([Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)).
- There is **no wall-clock timeout**. The hosting guide lists the missing session timeout as a known limitation and suggests `max_turns` instead ([hosting](https://code.claude.com/docs/en/agent-sdk/hosting)). BotDesk needs its own timer (`timeout` in the wrapper script, §4.3).
- For scale: Anthropic reports about $13 per developer per active day, $150–250 a month, and under $30 a day for 90% of users ([costs](https://code.claude.com/docs/en/costs)). Tokens cost far more than the computer: Anthropic puts a small container at about $0.05 an hour, against several dollars in tokens for one long session ([hosting](https://code.claude.com/docs/en/agent-sdk/hosting)).

### 2.4 Tools and permission modes

- `--allowedTools` approves tools without asking, using rule syntax such as `Bash(git diff *)`. `--disallowedTools` denies: a bare name removes the tool, and a scoped rule such as `Bash(rm *)` denies the matching calls. `--tools` limits which built-in tools exist at all ([CLI reference](https://code.claude.com/docs/en/cli-reference)).
- `--permission-mode`: `default`/`manual`, `acceptEdits`, `plan`, `auto` (a classifier reviews actions), `dontAsk` (deny anything that would prompt) and `bypassPermissions` ([permission modes](https://code.claude.com/docs/en/permission-modes)). Since v2.1.302, a `-p` run with no mode set starts in Manual, and calls that need approval are denied unless a rule, hook or prompt tool approves them ([permission modes](https://code.claude.com/docs/en/permission-modes)).
- `--permission-prompts none` (v2.1.259+) is for unattended runs. Anything that would prompt is denied, Claude is told not to retry, and the denials are listed in `permission_denials` ([headless](https://code.claude.com/docs/en/headless)).
- `bypassPermissions` is only for isolated environments **without internet access**. It gives no protection against prompt injection, and it refuses to start as root on Linux ([permission modes](https://code.claude.com/docs/en/permission-modes)). An Orgo computer has internet and BotDesk runs as root, so **do not use it**.
- `--permission-prompt-tool mcp__server__tool` hands each permission prompt to an MCP tool ([CLI reference](https://code.claude.com/docs/en/cli-reference)). The SDK has a `can_use_tool` callback for the same job ([Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)). Both are ways to relay the inner agent's prompts to BotDesk approval cards later (§4.9).

### 2.5 What a repository can make it run

This is the most important safety fact for BotDesk. A `-p` or SDK run **never shows the trust dialog**. In a folder nobody has trusted, it still **uses hooks, the `env` block and helper commands from the project's `.claude/settings.json`**, a project skill's hooks and `allowed-tools`, and it **connects `.mcp.json` servers without asking** ([permissions, "What runs before you trust a folder"](https://code.claude.com/docs/en/permissions)). The repository's `permissions.allow` rules are *not* used ([same page](https://code.claude.com/docs/en/permissions)).

The documented ways to keep repository content out ([permissions](https://code.claude.com/docs/en/permissions), [headless](https://code.claude.com/docs/en/headless)):

- `--setting-sources user`, so neither the project's settings nor its `.mcp.json` are read;
- `--bare`, which skips project hooks, skills, commands, subagents and `.mcp.json`. The project's `env` block still applies, so combine it with the flag above;
- `--settings '{"disableAllHooks": true}'`. Setting it in user settings alone is not enough, because project settings win;
- `--strict-mcp-config` with `--mcp-config` for only the servers you choose ([CLI reference](https://code.claude.com/docs/en/cli-reference)).

### 2.6 Working directory and sessions

- The agent works in the directory it was started in. `--add-dir` adds more directories ([CLI reference](https://code.claude.com/docs/en/cli-reference)). In the SDK, pass `cwd` ([Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)).
- `--resume <session_id>` continues a given session, from any directory on the same machine. `--continue` takes the latest one, `--session-id <uuid>` sets the ID up front, `--fork-session` branches a resumed session, and `--no-session-persistence` saves nothing ([headless](https://code.claude.com/docs/en/headless), [CLI reference](https://code.claude.com/docs/en/cli-reference)). Transcripts live under `~/.claude/projects/` ([hosting](https://code.claude.com/docs/en/agent-sdk/hosting)), so they survive an Orgo stop and start because the disk is kept. With `--resume`, a person can ask for changes as a follow-up.

### 2.7 Authentication

- Order of precedence: cloud provider (`CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or `CLAUDE_CODE_USE_FOUNDRY`), then `ANTHROPIC_AUTH_TOKEN` (a gateway bearer token), then `ANTHROPIC_API_KEY`, then `apiKeyHelper`, then `CLAUDE_CODE_OAUTH_TOKEN`, then profiles, then the subscription login. In `-p` mode, `ANTHROPIC_API_KEY` is always used when it is set ([authentication](https://code.claude.com/docs/en/authentication)).
- `claude setup-token` makes a one-year token for **subscription plans**, and bare mode does not read it ([authentication](https://code.claude.com/docs/en/authentication)). BotDesk should not use it (§2.10).
- **Amazon Bedrock:** `CLAUDE_CODE_USE_BEDROCK=1`, `AWS_REGION`, plus AWS credentials or a Bedrock API key in `AWS_BEARER_TOKEN_BEDROCK`. Pin models with `ANTHROPIC_DEFAULT_*_MODEL`. WebSearch does not work on Bedrock ([Bedrock](https://code.claude.com/docs/en/amazon-bedrock)).
- **Google Cloud's Agent Platform (formerly Vertex AI):** `CLAUDE_CODE_USE_VERTEX=1`, `CLOUD_ML_REGION`, `ANTHROPIC_VERTEX_PROJECT_ID`, plus Google credentials (ADC or `GOOGLE_APPLICATION_CREDENTIALS`) ([Agent Platform](https://code.claude.com/docs/en/google-vertex-ai)).
- **Gateways:** `ANTHROPIC_BASE_URL` with `ANTHROPIC_AUTH_TOKEN` routes through a proxy. Anthropic does not support routing Claude Code to non-Claude models through any gateway ([LLM gateways](https://code.claude.com/docs/en/llm-gateway)). So Claude Code is for Claude models only, through Anthropic or a cloud provider.

### 2.8 Sandboxing

- Claude Code's sandbox wraps the **Bash** commands Claude runs, and the processes they start, at the OS level. On Linux it uses bubblewrap for files and a network namespace plus a proxy (via `socat`) that checks each hostname against an allowlist. Install both with `apt-get install bubblewrap socat` ([sandboxing](https://code.claude.com/docs/en/sandboxing)).
- Useful settings: `sandbox.enabled`, `failIfUnavailable` (exit instead of quietly running unsandboxed), `allowUnsandboxedCommands: false` (strict mode), `network.allowedDomains` with `network.strictAllowlist`, `filesystem.allowWrite`/`denyRead`, and `sandbox.credentials`, which can deny environment variables and files to sandboxed commands ([sandboxing](https://code.claude.com/docs/en/sandboxing)).
- Limits: Claude's own Read/Edit/Write tools, web tools, MCP servers and hooks run **outside** the sandbox. By default, reads are allowed across the machine. Docker does not work inside it. On Ubuntu, AppArmor can block bubblewrap. The proxy does not inspect TLS, so domain fronting can get around the allowlist ([sandboxing](https://code.claude.com/docs/en/sandboxing), [secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment)). Whether bubblewrap's user namespaces work on an Orgo computer is **not verified**.
- Anthropic open-sourced the sandbox as **`@anthropic-ai/sandbox-runtime`** (`srt`). It is Apache-2.0, labelled a beta research preview, and wraps any process ([sandbox-runtime](https://github.com/anthropics/sandbox-runtime)). BotDesk could put the same filesystem and network limits around open-source agents that have no sandbox of their own (§4.6).
- For hosting, Anthropic recommends a **proxy outside the agent's boundary that injects the API key**, so the agent never sees it. Point `ANTHROPIC_BASE_URL` at the proxy. The guide also lists credential files to keep out of reach, such as `.env`, `~/.git-credentials`, `~/.aws/credentials` and `.npmrc` ([secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment)).

### 2.9 The Claude Agent SDK instead of the CLI

- The SDK runs the same agent loop and tools as a library. Python: `pip install claude-agent-sdk` (Python 3.10+, repository MIT, **bundles the Claude Code binary**) ([claude-agent-sdk-python](https://github.com/anthropics/claude-agent-sdk-python)). TypeScript: `@anthropic-ai/claude-agent-sdk` ([hosting](https://code.claude.com/docs/en/agent-sdk/hosting)). It runs a `claude` subprocess for each session ([hosting](https://code.claude.com/docs/en/agent-sdk/hosting)), and its use falls under the Commercial Terms ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)).
- Options match the CLI flags: `allowed_tools`, `disallowed_tools`, `permission_mode`, `can_use_tool`, `hooks`, `cwd`, `max_turns`, `max_budget_usd`, `resume`/`fork_session`, `setting_sources` (`[]` turns all three off), `sandbox` and `env`. The final `ResultMessage` carries `subtype` (`success`, `error_max_turns`, `error_max_budget_usd`…), `total_cost_usd`, `num_turns`, `session_id` and `permission_denials` ([Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)).
- Where it would run for BotDesk: **on the bot's computer**, as a small driver script. Running it in the BotDesk API process would run the tools on BotDesk's server. Its advantage over `claude -p` is the `can_use_tool` callback and hooks, which make a relay of permission prompts to BotDesk approvals easy. For v1 the CLI is simpler: no extra runtime, and the same "process writes JSONL" shape as the other agents.
- Anthropic also hosts the loop itself (Managed Agents, with an optional self-hosted sandbox) ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)). That would bypass the bot's Orgo computer and tie BotDesk to one provider, so it is out of scope here.

### 2.10 Licence and terms: may BotDesk install Claude Code with the user's key?

- **Claude Code is not open source.** The repository's licence is "© Anthropic PBC. All rights reserved", with use subject to the Commercial Terms ([LICENSE.md](https://github.com/anthropics/claude-code/blob/main/LICENSE.md)). API-key users fall under the Commercial Terms ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). BotDesk would not depend on it in code: it is installed at run time, from Anthropic's installer, onto the organization's computer, and only if the organization picks it. That is the same as Orgo, a proprietary service BotDesk calls. The MIT/Apache/BSD/ISC rule in AGENTS.md covers BotDesk's own dependencies. Even so, the default "any provider" path should stay open source (§4.8).
- **Running it in a product is allowed, with conditions.** Under "Can customers offer Claude Code in their products?", preinstalling or running it in hosted sandboxes or agent infrastructure requires accepting the Commercial Terms and two conditions ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)):
  - "The Claude Code binary must not be modified." BotDesk must not remove its built-in sign-in methods either.
  - Each end user must authenticate with their own Anthropic API key, "Claude subscription plan credentials", or their own Bedrock, Agent Platform or Foundry credentials. Usage is billed to them, and the product may not pay for, resell or sit between that usage. (The subscription option is for a person signing in to the binary themselves; see the next point.)
  - BotDesk's model already fits this: each organization brings its own keys and there are no paid plans ([ADR 0008](../adr/0008-free-and-open-source.md)). The Commercial Terms separately forbid reselling the Services without approval (§D.4(a), [Commercial Terms](https://www.anthropic.com/legal/commercial-terms)). **Managed hosting of BotDesk must keep each organization's own key**: never one shared key.
- **Subscription logins: no.** The Agent SDK page says Anthropic "does not allow third party developers to offer claude.ai login" for their products ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)). The legal page adds that developers may not collect, store or sit between claude.ai credentials or session tokens, and that plan limits assume ordinary, individual use ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). The same page does let an end user sign in to the unmodified binary with their own subscription through Anthropic's flow. But an unattended bot working for a team, with a token BotDesk would have to keep, does not fit that. This matches the earlier finding: **API keys (or cloud provider credentials) only.**
- **Naming:** BotDesk may say in plain text that it "runs Claude Code". It may not use the Claude Code or Anthropic names or logos in its own feature names, or suggest Anthropic endorses it ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). So the feature is "Coding agent", and "Claude Code" appears only as one choice in a `Select`.

---

## 3. Open-source coding agents

### 3.1 OpenAI Codex CLI

- **Licence:** Apache-2.0. **Install:** `npm install -g @openai/codex`, Homebrew, or release binaries ([openai/codex](https://github.com/openai/codex)).
- **Headless:** `codex exec "<task>"` prints progress to stderr and only the final message to stdout. `--json` turns stdout into JSONL events (`thread.started`, `turn.started`, `turn.completed`, `turn.failed`, `item.*`, `error`). Other flags: `-o <file>` saves the last message, `--output-schema` gives structured output, `--skip-git-repo-check`, `--ephemeral`. Resume with `codex exec resume --last` or `codex exec resume <SESSION_ID>` ([non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode); developers.openai.com redirects there).
- **Sandbox and approvals:** `--sandbox read-only` (the default for exec), `workspace-write` or `danger-full-access`. `--full-auto` is no longer supported ([non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)). In `workspace-write`, network access is opt-in through `sandbox_workspace_write.network_access`. `approval_policy` is `on-request`, `never`, or a granular table ([config reference](https://learn.chatgpt.com/docs/config-file/config-reference)). On Linux the sandbox uses bubblewrap and needs unprivileged user namespaces ([sandboxing](https://learn.chatgpt.com/docs/sandboxing)).
- **Keys:** for exec, set `CODEX_API_KEY` on that one call only. The docs warn against setting it for a whole job that runs repository-controlled code ([non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)). API keys are the recommended default for automation. `cli_auth_credentials_store = "ephemeral"` keeps them in memory only ([auth](https://learn.chatgpt.com/docs/auth)).
- **Other providers:** `[model_providers.<id>]` with `base_url` and `env_key`. But `wire_api` accepts only `responses`, so a provider must offer the OpenAI **Responses** API ([config reference](https://learn.chatgpt.com/docs/config-file/config-reference)). `--oss` uses local Ollama or LM Studio ([advanced config](https://learn.chatgpt.com/docs/config-file/config-advanced)). Groq has a Responses API in beta ([Groq](https://console.groq.com/docs/responses-api)) and OpenRouter has a stateless one ([OpenRouter](https://openrouter.ai/docs/api/reference/responses/overview)). Whether Codex works well through either is **not verified**. Anthropic keys do not work.
- **Limits:** the pages read document no turn or USD cap for `exec`. BotDesk must enforce time itself.

### 3.2 OpenCode

- **Licence:** MIT ([anomalyco/opencode](https://github.com/anomalyco/opencode)). **Install:** `curl -fsSL https://opencode.ai/v2/install | bash` or `npm i -g @opencode/cli@latest` ([README](https://raw.githubusercontent.com/anomalyco/opencode/dev/README.md)). **Version 2 is current.** The V1 docs now point to V2 ([V1 CLI docs](https://opencode.ai/v1/docs/cli/)), and field names changed (`permissions`/`shell` instead of `permission`/`bash`) ([V2 permissions](https://opencode.ai/v2/docs/permissions/)). Expect churn.
- **Headless:** `opencode run` with `--model provider/model`, `--continue`, `--session <id>`, `--format json` (newline-delimited JSON), `--file`, `--agent`, `--auto` (approve whatever no rule denies) and `--archived`. `opencode serve` runs a headless HTTP API, and `opencode acp` speaks the Agent Client Protocol over stdio ([CLI commands](https://opencode.ai/docs/cli/commands/)).
- **Permissions:** ordered `allow` / `ask` / `deny` rules on shell commands, edits, web fetches and outside directories. The last match wins and the default is `ask`. Access outside the project is **allowed by default** unless you add an `external_directory` rule ([permissions](https://opencode.ai/docs/permissions/)). What `run` does with an `ask` when `--auto` is not given is not stated on the V2 commands page (check `run --help`).
- **Keys and providers:** a provider catalogue from models.dev. The providers page names OpenAI, Anthropic, OpenRouter (`OPENROUTER_API_KEY`), Ollama, OpenAI-compatible servers, Azure, Bedrock, Vertex, GitHub Copilot, LM Studio and vLLM ([providers](https://opencode.ai/docs/providers)). Groq is not named there; it would go through the OpenAI-compatible option.
- **Limits:** no turn or USD cap is documented on the pages read.

### 3.3 Aider

- **Licence:** Apache-2.0 ([Aider-AI/aider](https://github.com/Aider-AI/aider)). **Latest:** 0.86.2 on 12 February 2026, for Python 3.10–3.12 ([PyPI](https://pypi.org/project/aider-chat/)). Releases have slowed.
- **Headless:** `aider --message "<task>" file…` (or `--message-file`) does one instruction and exits ([scripting](https://aider.chat/docs/scripting.html)). Other flags: `--yes-always` answers every confirmation, `--auto-commits`/`--no-auto-commits`, and `--auto-test` with `--test-cmd` runs tests after changes ([options](https://aider.chat/docs/config/options.html)). The Python API is not officially supported ([scripting](https://aider.chat/docs/scripting.html)).
- **Keys:** `--anthropic-api-key`, `--openai-api-key`, `--api-key provider=key`, environment variables or `.env` ([API keys](https://aider.chat/docs/config/api-keys.html)). Supported providers include OpenAI, Anthropic, Gemini, Groq, OpenRouter, DeepSeek, xAI, Ollama, OpenAI-compatible servers, Bedrock and Vertex ([LLMs](https://aider.chat/docs/llms.html)).
- **Fit:** a pair programmer that edits named files. It suggests shell commands rather than running them on its own ([options](https://aider.chat/docs/config/options.html)), and no JSON event stream is documented. That makes it safer, but weaker for "complex tasks".

### 3.4 Goose

- **Licence:** Apache-2.0. Goose is now part of the Agentic AI Foundation (AAIF) at the Linux Foundation (repository `aaif-goose/goose`; the old `block/goose` address leads there), works with any LLM, and connects to more than 85 providers ([goose repository](https://github.com/block/goose)). **Install:** `curl -fsSL https://github.com/aaif-goose/goose/releases/download/stable/download_cli.sh | bash` (same page).
- **Headless:** `goose run -t "<task>"` (or `-i file`, or `--recipe`). Other flags: `--max-turns` (default 1000), `--max-tool-repetitions`, `--output-format text|json|stream-json`, `--provider`, `--model`, `-n/--name`, `-r/--resume`, `--no-session`, `--with-builtin developer`, and `--container` to run extensions in Docker ([CLI commands](https://goose-docs.ai/docs/guides/goose-cli-commands)). `GOOSE_MODE=auto` approves actions in unattended runs. The headless guide advises explicit instructions, checking exit codes, and `GOOSE_MAX_TURNS` against runaway runs ([headless goose](https://goose-docs.ai/docs/tutorials/headless-goose)).
- **Keys:** for unattended runs, turn off keyring access (`GOOSE_DISABLE_KEYRING=1`) and pass keys as environment variables ([CLI commands](https://goose-docs.ai/docs/guides/goose-cli-commands)): `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, or `OLLAMA_HOST` for Ollama. Custom providers must speak the OpenAI, Anthropic or Ollama format ([providers](https://goose-docs.ai/docs/getting-started/providers)).
- **Gaps:** no USD cap and no OS sandbox are documented on the pages read. BotDesk adds a wall-clock limit, a non-root user and (if it works on Orgo) `srt`.

### 3.5 OpenHands

- **Licence:** MIT ([LICENSE](https://raw.githubusercontent.com/OpenHands/OpenHands/main/LICENSE)). It works with any LLM ([OpenHands/OpenHands](https://github.com/OpenHands/OpenHands)).
- **The CLI is legacy.** The headless page says the CLI is no longer actively maintained. It ran as `openhands --headless -t "<task>"` with `--json` JSONL output, and always in always-approve mode ([headless mode](https://docs.openhands.dev/openhands/usage/run-openhands/headless-mode)). The current way to run it locally is **Agent Canvas** (`npm install -g @openhands/agent-canvas`) ([OpenHands/OpenHands](https://github.com/OpenHands/OpenHands)).
- **Software Agent SDK** (MIT): `pip install -U openhands-sdk openhands-tools`, with any LiteLLM model (`LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL`). Local, Docker or remote workspaces, run with `Conversation(...).run()` ([SDK getting started](https://docs.openhands.dev/sdk/getting-started.md), [software-agent-sdk](https://github.com/OpenHands/software-agent-sdk)).
- **Fit:** strong, but heavier (a Python stack, with Docker sandboxes in mind), and the simple headless CLI is going away. Not a first choice for a plain Orgo computer.

### 3.6 Others worth knowing

- **mini-swe-agent** (MIT). Bash is its only tool, and each action runs on its own through `subprocess.run`. Models come through LiteLLM, OpenRouter or Portkey. The project claims over 74% on SWE-bench Verified ([SWE-agent/mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent)). Headless: `mini -t "<task>" -y --exit-immediately -l <cost limit> -m <model> -o traj.json` ([mini usage](https://mini-swe-agent.com/latest/usage/mini/)). It is tiny and easy to audit, and has a cost limit, but no sandbox at all. A good candidate for BotDesk evals.
- **Qwen Code** (Apache-2.0). It started from Gemini CLI and has been independent since v0.1. Headless with `qwen -p "…"`. It supports OpenAI, Anthropic, Gemini and Qwen APIs plus local models. Install with `npm install -g @qwen-code/qwen-code@latest` (Node 22+) ([QwenLM/qwen-code](https://github.com/QwenLM/qwen-code)).
- **Gemini CLI** (Apache-2.0). Headless with `-p`, JSON and streaming JSON output, and exit code 53 when the turn limit is reached ([headless](https://geminicli.com/docs/cli/headless/)). It takes only Google sign-in, Gemini keys or Vertex. Free and Google AI Pro/Ultra users have moved to Antigravity CLI ([google-gemini/gemini-cli](https://github.com/google-gemini/gemini-cli)). Not a fit.
- **Crush** (Charm). Its licence is **FSL-1.1-MIT** ([charmbracelet/crush](https://github.com/charmbracelet/crush)), a source-available licence that only turns MIT later. Leave it out.

### 3.7 Comparison

| Agent | Licence | Headless command | Machine-readable output | Built-in limits | Permission control / sandbox | Keys it takes | Works with any of BotDesk's providers? |
|---|---|---|---|---|---|---|---|
| **Claude Code** | Proprietary (Commercial Terms) | `claude --bare -p "…"` | `json`, `stream-json` (+ partial tokens), `--json-schema` | `--max-turns`, `--max-budget-usd`; no wall clock | Allow/deny rules, 6 modes, `--permission-prompts none`; OS sandbox (bubblewrap) with domain allowlist | `ANTHROPIC_API_KEY`, `apiKeyHelper`, Bedrock, Agent Platform, Foundry, Anthropic-format gateway | **Claude models only** |
| **Codex CLI** | Apache-2.0 | `codex exec "…"` | `--json` JSONL, `-o`, `--output-schema` | None documented for exec | `--sandbox read-only / workspace-write / danger-full-access` (bubblewrap), network opt-in, `approval_policy` | `CODEX_API_KEY`, custom `env_key` | OpenAI; others only through a **Responses API** endpoint (Groq beta, OpenRouter; not verified). No Anthropic |
| **OpenCode** | MIT | `opencode run "…"` / `opencode serve` | `--format json` NDJSON; HTTP API | None documented | allow/ask/deny rules; `--auto`; no OS sandbox | Provider env vars or `/connect`; models.dev catalogue | Anthropic, OpenAI, OpenRouter, Ollama, OpenAI-compatible (Groq through that) |
| **Goose** | Apache-2.0 (Linux Foundation AAIF) | `goose run -t "…"` | `--output-format json / stream-json` | `--max-turns`, `--max-tool-repetitions`; no USD cap | `GOOSE_MODE=auto`; extensions can run in Docker (`--container`); no OS sandbox documented | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, Ollama, custom | **Yes**: all four named, plus 85+ providers |
| **Aider** | Apache-2.0 | `aider --message "…" files` | None documented | None | `--yes-always`; edits files, suggests (doesn't run) shell commands | `--api-key provider=key`, env, `.env` | Yes: Groq, OpenRouter, Anthropic, OpenAI and more |
| **OpenHands** | MIT | Legacy CLI `openhands --headless -t`; now the SDK | `--json` JSONL (legacy) | SDK settings | Headless always-approve; Docker/remote workspaces in the SDK | LiteLLM (`LLM_API_KEY`, `LLM_MODEL`) | Yes (LiteLLM) |
| **mini-swe-agent** | MIT | `mini -t "…" -y --exit-immediately` | Trajectory JSON file | `-l` cost limit | None (yolo or confirm) | LiteLLM / OpenRouter | Yes (LiteLLM) |

### 3.8 Which work with any provider

- **Goose** documents keys for all of BotDesk's providers: Anthropic, OpenAI, Groq, OpenRouter, and Ollama or OpenAI-compatible custom servers ([providers](https://goose-docs.ai/docs/getting-started/providers)). Aider, OpenHands and mini-swe-agent (LiteLLM) and OpenCode (models.dev) also cover most of them.
- **Claude Code** only covers Claude models, through Anthropic, Bedrock, Agent Platform, Foundry or a gateway ([LLM gateways](https://code.claude.com/docs/en/llm-gateway)).
- **Codex** covers OpenAI, plus anything with a Responses API ([config reference](https://learn.chatgpt.com/docs/config-file/config-reference)).
- **A free Groq key is a poor fit** for any of them. Coding agents send large contexts, and BotDesk has already hit Groq's 8,000-tokens-a-minute free tier with ordinary bots ([ADR 0024](../adr/0024-on-demand-tools.md)).

---

## 4. Recommendation for BotDesk

### 4.1 Shape: hand the task to "the coding agent on my computer"

Model it on **handoffs** ([ADR 0014](../adr/0014-handoffs-and-tasks.md)), which already solve "give work away, wait, get the result back":

1. A new core plugin, `coding`, offered only to bots whose computer is **cloud**, next to the `computer` plugin.
2. `coding.start` creates a task (owner: the coding agent on the bot's computer; status `queued` → `working` → `done` / `failed` / `cancelled`), starts the agent detached on the computer, and **pauses the run** the way a handoff does (`waiting_handoff`, a LangGraph interrupt). The chat lock is released while it waits.
3. A background **job** (ADR 0005 queue) polls the computer every few seconds. It updates the task's **card** live (`task_updated`), and when the agent ends it resumes the run **once** with the result. The resumed run is **tainted** (the result is outside text), so anything above `write-internal` after that asks ([ADR 0004](../adr/0004-agent-runtime-and-safety.md) §5).
4. Stop on the run stops the agent. A task that runs past its time limit fails with "timed out", and the run carries on.

Naming: GLOSSARY.md reserves **Task** for a handoff's work and **Job** for the queue. Either widen Task to "work handed to a bot *or to a coding agent*", or add a new term. Decide this in the ADR (`mattpocock-skills:domain-modeling`).

### 4.2 Tools and risk classes

| Tool | Risk | Why |
|---|---|---|
| `coding.start` {task, folder, agent?, model?, maxMinutes, maxUsd} | **`spend`**: asks at every level, Autonomous too, and no Always-allow in v1 ([ADR 0026](../adr/0026-always-allow-approval-rules.md)) | It spends the organization's model money outside BotDesk's per-call budget check, and runs many commands nobody approves one by one. The card shows the task (editable), the folder and branch, agent and model, limits, the network allowlist, which key pays (the org's or the requester's own, the same rule as runs), and "can't push". |
| `coding.status` {taskId} | `read` | The latest progress lines, cost so far, state. The poller does this anyway; the tool lets the model check. |
| `coding.continue` {taskId, message} | `spend` | Follow-up instructions in the same session (`claude --resume`, `codex exec resume`, `goose run --resume`, `opencode run --session`). |
| `coding.stop` {taskId} | `write-internal` | SIGINT, then SIGTERM after a grace period. |
| `coding.result` {taskId} | `read` | Summary, diffstat, the patch saved to Files, tests claimed, cost, turns, time. |

Installing the agent is part of `start`. BotDesk runs a fixed install script with a **pinned version** and the vendor's checksum or signature check (Claude Code: a signed manifest ([setup](https://code.claude.com/docs/en/setup))), with auto-update off. The model never writes the install command.

### 4.3 Running past 300 seconds

- **Do not use an Orgo app (service) for a coding task.** Apps start again at boot ([orgo-api.md](orgo-api.md)), so an idle stop and restart would quietly run the task (and spend) again.
- Instead, one short shell call starts a **detached wrapper** and returns at once:
  `setsid nohup /opt/botdesk/coding-task <taskId> >/dev/null 2>&1 &`.
  The wrapper, written by BotDesk and installed with the agent:
  - creates `~/.botdesk/tasks/<id>/` and runs as an unprivileged user (`agent`), not root;
  - makes a **git worktree on a new branch** (`botdesk/<id>`), so the main checkout is untouched and discarding is one command;
  - runs the agent under `timeout --signal=INT --kill-after=60 <maxMinutes*60>`, sending JSONL to `events.jsonl` and errors to `stderr.log`;
  - writes `exit_code`, `git diff --stat`, the full `git diff` into `result.patch`, and `git status --porcelain`.
- **The poller** reads new bytes with `tail -c +<offset> events.jsonl | head -c 65536` and checks `exit_code`. That is one cheap Orgo call per poll. If the process is gone with no `exit_code` (the computer restarted), the task becomes "interrupted", and `coding.continue` can resume it by session ID.
- **Idle stop:** while a task is open, the `stop_idle_computers` job must skip that computer. Each poll also counts as use. Otherwise the 20-minute idle stop ([ADR 0020](../adr/0020-cloud-computers-for-bots.md)) kills long tasks.
- **Limits:** a default of 30 minutes (handoff tasks already time out at 60 ([ADR 0014](../adr/0014-handoffs-and-tasks.md))), a maximum of 120, a turn cap, a USD cap, and **one open coding task per bot**.

### 4.4 Streaming progress into the chat

- Each agent gets an adapter that turns its JSONL into a few common events: `step` (tool name and a short argument: "Edited src/auth.py", "Ran npm test, exit 1"), `text` (the agent's own words, shortened), `cost` (when the agent reports it), and `done`. Claude's `stream-json` (`tool_use` blocks, `result`), Codex's `item.*`, Goose's `stream-json` and OpenCode's NDJSON all map to this. **Not verified:** Goose's and OpenCode's exact event fields. Write each adapter against a recorded sample.
- The card shows a live, throttled step list (say, one update every 5 to 10 seconds) rather than a chat message per step. Everything shown is outside text and must not render as markup.

### 4.5 Where the key lives

- **v1: a key for that one process.** BotDesk looks up the key exactly as a run does (the requester's own key, else the organization's ([backend guide, Models and keys](../backend/README.md#models-and-keys))). It writes the key to a `0600` file readable only by the wrapper, and the wrapper exports it to the agent's environment and nothing else.
  - The key never appears in tool arguments, the approval card, `tool_executions`, chat, logs or `/root/.env`. Every Orgo app loads that file, so it must stay clean.
  - For Claude Code, also deny the variable to sandboxed commands (`sandbox.credentials`, [sandboxing](https://code.claude.com/docs/en/sandboxing)).
  - Be honest in the UI: a program running as the same user on the same machine can in principle reach a key in its environment. So recommend **a separate key just for coding tasks, with a spend limit at the provider** (Anthropic Console workspaces have spend limits ([costs](https://code.claude.com/docs/en/costs))).
- **v2: a model proxy in the BotDesk API.** The agent gets `ANTHROPIC_BASE_URL` (or an OpenAI-compatible base URL) pointing at BotDesk plus a one-task token, and BotDesk adds the real key. This is the pattern Anthropic recommends, so the agent never sees the key ([secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment)). It also gives exact metering and a hard budget stop. It needs a BotDesk the Orgo computer can reach (managed hosting, not a laptop), and streaming pass-through for each API format.
- **No other secrets in the task user's reach:** no git push credentials, no `.env` of the org. Clone with a short-lived read-only token, or let the bot clone it beforehand as root. Pushing happens after review, through BotDesk (§4.7).

### 4.6 Settings per agent

- **Claude Code** (the strongest controls):

  ```bash
  timeout --signal=INT --kill-after=60 1800 \
    claude --bare -p "$(cat task.md)" \
      --output-format stream-json --verbose \
      --model sonnet --max-turns 80 --max-budget-usd 4 \
      --permission-mode acceptEdits --allowedTools "Bash" \
      --disallowedTools "Bash(git push *)" "WebFetch" "WebSearch" \
      --permission-prompts none \
      --setting-sources user --strict-mcp-config \
      --settings ~/.botdesk/tasks/$ID/claude-settings.json \
      > events.jsonl 2> stderr.log
  ```

  `claude-settings.json` contains:
  - `disableAllHooks: true`;
  - a sandbox with `enabled`, `failIfUnavailable` and `allowUnsandboxedCommands: false`;
  - `network.allowedDomains` (package registries and the git host) with `strictAllowlist`;
  - `credentials` denying `ANTHROPIC_API_KEY`.

  This allows any Bash command, but only inside the sandbox: writes only in the worktree, network only to listed hosts, and deny rules still apply. Every flag is from the [CLI reference](https://code.claude.com/docs/en/cli-reference), [headless](https://code.claude.com/docs/en/headless) and [sandboxing](https://code.claude.com/docs/en/sandboxing). **Not verified:** whether bubblewrap runs on an Orgo computer. `failIfUnavailable` makes that fail loudly. The fallback is a narrow `--allowedTools` list (`Bash(npm test *)`, `Bash(pytest *)`…).
- **Goose:**

  ```bash
  GOOSE_DISABLE_KEYRING=1 GOOSE_MODE=auto \
    goose run -t "…" --with-builtin developer \
      --provider <p> --model <m> \
      --max-turns 80 --output-format stream-json -n botdesk-<id>
  ```

  It has no OS sandbox of its own. Run it as the unprivileged user, and **wrap it in `srt`** (Anthropic's Apache-2.0 sandbox runtime, beta) with the provider's API host added to the allowlist ([sandbox-runtime](https://github.com/anthropics/sandbox-runtime)). Not verified on Orgo.
- **Codex:**

  ```bash
  CODEX_API_KEY=… codex exec --json --sandbox workspace-write -o last.md "…"
  ```

  Network is off by default in `workspace-write`. Turn it on only if the task needs to install packages ([config reference](https://learn.chatgpt.com/docs/config-file/config-reference)).

### 4.7 How a person reviews the result

- The card at the end shows the agent's final summary (untrusted, wrapped like other outside text), files changed (`--stat`), **View diff** (the patch saved to the bot's Files with the existing `computer.download` path, up to 10 MB), the tests it says it ran, and cost, turns and time.
- The resumed bot writes its answer with **evidence**. It can rerun the project's tests itself with `computer.run` (which asks, or is covered by an "Always allow `npm test`" rule ([ADR 0026](../adr/0026-always-allow-approval-rules.md))) instead of trusting the agent's claim.
- Next steps are separate, normal BotDesk actions:
  - **Ask for changes** (`coding.continue`, `spend`);
  - **Discard** (remove the worktree and branch);
  - **Push branch** (`computer.run git push`, `write-external` with open egress, so a tainted run asks);
  - **Open pull request** (the GitHub plugin, `external-send`, asks).

  The coding agent itself never pushes or deploys.

### 4.8 Which agents to build first

1. **Claude Code adapter**, offered when the organization has an Anthropic key (or Bedrock or Agent Platform). It has the most complete headless contract: a USD cap, a turn cap, deny rules, a sandbox, untrusted-folder controls and resume. Label it "Claude Code (by Anthropic)" in the agent `Select`.
2. **Goose adapter** as the open-source default for every other provider (OpenAI, Groq, OpenRouter, Gemini through OpenAI-compatible, custom). Apache-2.0, Linux Foundation governance, keys for all of BotDesk's providers documented.
3. Later: **Codex** for OpenAI keys. **OpenCode** once V2 settles. **mini-swe-agent** for evals.
   Skip Aider (edit-only, slower releases), the OpenHands CLI (unmaintained), Gemini CLI (Google-only, being replaced) and Crush (FSL).

The choice follows the bot's model provider by default, and an owner or admin can change it per bot.

### 4.9 Later

- **Approvals inside the task:** relay the inner agent's permission prompts to BotDesk approval cards. Use a small driver on the computer (Agent SDK `can_use_tool`, or `--permission-prompt-tool` with a local stdio MCP server). It writes `permission-request.json` and waits, the poller turns that into an approval, and BotDesk writes the answer back. That keeps "ask before risky actions" inside long tasks without the computer having to reach BotDesk.
- **A `spend` Always-allow with a cap**, once budgets for coding tasks exist. ADR 0026 left `spend` out because spending needs a budget first.
- **Usage:** record each task as usage `kind: "coding_agent"`. Take the cost from the agent's own report (Claude's `total_cost_usd`), else from tokens at BotDesk's price list. Check the bot's and the organization's budget before starting and on every poll, and stop the task when either is reached.

### 4.10 To test on a real Orgo computer before writing the ADR

- Does bubblewrap (Claude Code's sandbox, Codex's sandbox, `srt`) work there, or do user namespaces or AppArmor block it?
- Does a `setsid nohup` process keep running between shell calls and when nobody is watching? How long does a Claude Code or Goose install take on Orgo's network?
- Record real `stream-json` samples from Claude Code and Goose for a small task, to write the adapters.
- Run one real task end to end (clone, fix, tests, diff) to measure time, tokens and cost.

---

## 5. Risks and mitigations

| Risk | What could happen | Mitigation |
|---|---|---|
| **Prompt injection from the repository** | A README, issue text, test output or `CLAUDE.md`/`AGENTS.md` tells the agent to send the key out, push, or run something. Claude Code `-p` even runs project hooks and `.mcp.json` servers by default ([permissions](https://code.claude.com/docs/en/permissions)) | `--bare`, `--setting-sources user`, `disableAllHooks`, `--strict-mcp-config`; sandbox with a network allowlist; no push credentials; deny `git push`; a person reviews the diff; the result taints the run |
| **Secrets leak** | The model key, git tokens or `.env` files on the computer get read and sent out | Key only in the agent process (later: proxy); a separate key with a provider spend limit; unprivileged task user; nothing in `/root/.env`; sandbox `credentials` deny; the files Anthropic lists kept out of reach ([secure deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment)) |
| **Runaway cost** | A long loop spends far more than expected. Claude's USD cap is an estimate that can overshoot ([CLI reference](https://code.claude.com/docs/en/cli-reference)); Goose, Codex and OpenCode document no USD cap | `spend` approval with a stated cap; turn cap; wall-clock `timeout`; one task per bot; budget check on every poll; provider-side spend limit; later the metering proxy |
| **Runaway time or processes** | The agent hangs, or leaves dev servers and watchers running; the computer never idles | `timeout` with SIGINT then a kill; bare mode turns off Claude's background commands ([headless](https://code.claude.com/docs/en/headless)); the wrapper kills its process group at the end |
| **Task runs twice** | An Orgo app restarts at boot and re-runs the task | Detached process, not an Orgo app; a marker file; `coding.start` is not idempotent, so a lost answer stops the run for a person (like `computer.run`) |
| **Malicious dependencies** | `npm install` or `pip install` runs install scripts | Same sandbox and allowlist; the task user can't reach secrets; a person reviews lockfile changes in the diff |
| **Damage outside the folder** | The agent edits other projects or system files | Git worktree; sandbox writes limited to the worktree; unprivileged user; never `bypassPermissions` or `danger-full-access` on an internet-connected computer ([permission modes](https://code.claude.com/docs/en/permission-modes)) |
| **Terms and branding** | Breaking Anthropic's conditions | Unmodified binary from Anthropic's installer; each organization's own key; no claude.ai login; "Claude Code" only as plain text in a choice list ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)) |
| **Vendor churn** | Flags change (Codex dropped `--full-auto` and the `chat` wire API; OpenCode V2 renamed fields) | Pin versions; one adapter per agent with recorded-sample tests; check `--version` before each run |

---

## Sources

**Anthropic (Claude Code, Agent SDK, terms)**

- Run Claude Code programmatically (headless): https://code.claude.com/docs/en/headless
- CLI reference: https://code.claude.com/docs/en/cli-reference
- Advanced setup (install, versions, updates, signatures): https://code.claude.com/docs/en/setup
- Authentication: https://code.claude.com/docs/en/authentication
- Configure permissions (incl. "What runs before you trust a folder"): https://code.claude.com/docs/en/permissions
- Permission modes: https://code.claude.com/docs/en/permission-modes
- Sandboxing: https://code.claude.com/docs/en/sandboxing
- Securely deploying AI agents: https://code.claude.com/docs/en/agent-sdk/secure-deployment
- Hosting the Agent SDK: https://code.claude.com/docs/en/agent-sdk/hosting
- Agent SDK overview: https://code.claude.com/docs/en/agent-sdk/overview
- Agent SDK Python reference: https://code.claude.com/docs/en/agent-sdk/python
- Claude Code on Amazon Bedrock: https://code.claude.com/docs/en/amazon-bedrock
- Claude Code on Google Cloud's Agent Platform: https://code.claude.com/docs/en/google-vertex-ai
- Other LLM gateways: https://code.claude.com/docs/en/llm-gateway
- Manage costs: https://code.claude.com/docs/en/costs
- Legal and compliance: https://code.claude.com/docs/en/legal-and-compliance
- Commercial Terms of Service: https://www.anthropic.com/legal/commercial-terms
- Claude Code licence: https://github.com/anthropics/claude-code/blob/main/LICENSE.md
- claude-agent-sdk-python: https://github.com/anthropics/claude-agent-sdk-python
- sandbox-runtime: https://github.com/anthropics/sandbox-runtime

**OpenAI Codex**

- Repository: https://github.com/openai/codex
- Non-interactive mode: https://learn.chatgpt.com/docs/non-interactive-mode
- Advanced configuration: https://learn.chatgpt.com/docs/config-file/config-advanced
- Configuration reference: https://learn.chatgpt.com/docs/config-file/config-reference
- Authentication: https://learn.chatgpt.com/docs/auth
- Sandboxing: https://learn.chatgpt.com/docs/sandboxing

**OpenCode**

- Repository: https://github.com/anomalyco/opencode
- README: https://raw.githubusercontent.com/anomalyco/opencode/dev/README.md
- CLI commands (V2): https://opencode.ai/docs/cli/commands/
- CLI (V1): https://opencode.ai/v1/docs/cli/
- Permissions (V2): https://opencode.ai/v2/docs/permissions/
- Providers: https://opencode.ai/docs/providers

**Aider**

- Repository: https://github.com/Aider-AI/aider
- Scripting: https://aider.chat/docs/scripting.html
- Options reference: https://aider.chat/docs/config/options.html
- API keys: https://aider.chat/docs/config/api-keys.html
- LLMs: https://aider.chat/docs/llms.html
- PyPI: https://pypi.org/project/aider-chat/

**Goose**

- Repository: https://github.com/block/goose (now aaif-goose/goose)
- Headless goose: https://goose-docs.ai/docs/tutorials/headless-goose
- CLI commands: https://goose-docs.ai/docs/guides/goose-cli-commands
- Providers: https://goose-docs.ai/docs/getting-started/providers

**OpenHands**

- Repository: https://github.com/OpenHands/OpenHands
- Licence: https://raw.githubusercontent.com/OpenHands/OpenHands/main/LICENSE
- Headless mode (legacy): https://docs.openhands.dev/openhands/usage/run-openhands/headless-mode
- Software Agent SDK: https://github.com/OpenHands/software-agent-sdk
- SDK getting started: https://docs.openhands.dev/sdk/getting-started.md

**Others**

- mini-swe-agent: https://github.com/SWE-agent/mini-swe-agent
- mini usage: https://mini-swe-agent.com/latest/usage/mini/
- Qwen Code: https://github.com/QwenLM/qwen-code
- Gemini CLI: https://github.com/google-gemini/gemini-cli
- Gemini CLI headless: https://geminicli.com/docs/cli/headless/
- Crush: https://github.com/charmbracelet/crush

**Provider APIs**

- Groq Responses API: https://console.groq.com/docs/responses-api
- OpenRouter Responses API: https://openrouter.ai/docs/api/reference/responses/overview

**BotDesk (this repository)**

- [ADR 0004](../adr/0004-agent-runtime-and-safety.md), [ADR 0008](../adr/0008-free-and-open-source.md), [ADR 0014](../adr/0014-handoffs-and-tasks.md), [ADR 0020](../adr/0020-cloud-computers-for-bots.md), [ADR 0024](../adr/0024-on-demand-tools.md), [ADR 0026](../adr/0026-always-allow-approval-rules.md)
- [docs/research/orgo-api.md](orgo-api.md), [docs/backend/README.md](../backend/README.md), [docs/architecture/high-level.md](../architecture/high-level.md), [GLOSSARY.md](../../GLOSSARY.md)
