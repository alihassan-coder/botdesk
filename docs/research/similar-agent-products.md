# Similar agent products: how they work under the hood, and what BotDesk should learn

> Researched 2026-12-03. This market changes monthly: re-check anything you quote.
> **Sources.** Every claim links to its source. Unless a claim is marked **[secondary]**, the source is the company's own docs, engineering blog, help centre or repository. **(excerpt)** means a primary page we could only read through a search engine's excerpt, because the page itself would not load or now redirects.
> **Related notes.** [competitors.md](competitors.md) covers the market, launches and prices (2026-11-11). [agent-memory.md](agent-memory.md) goes deep on memory. [coding-agents-on-bot-computers.md](coding-agents-on-bot-computers.md) covers coding agents. [grok-bot-teardown.md](grok-bot-teardown.md) is the product BotDesk is modelled on. This note is about the machinery: the loop, the computer, memory, approvals and long tasks.

## Summary

**Three findings that matter most**

1. **The best agents share one simple loop and differ in discipline around it.** Each is one model calling tools in a loop. Around that loop sit four habits: a written plan or notes file that the agent keeps rewriting, helpers that research in a clean context and return a short summary, compaction, and a check before saying "done". The published gains come from these harness changes, not from new architectures:
   - Anthropic's lead-plus-subagents research system scored 90.2% better than a single agent, at about 15× the tokens ([Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)).
   - Jules's planning critic cut task failures by 9.5% ([Jules](https://jules.google/docs/changelog/2026-01-26-1.md)).
   - Manus's new harness cost 32% less ([Manus](https://manus.im/blog/introducing-manus-2-0)).
   - Claude Code's sandbox removed 84% of permission prompts ([Anthropic](https://www.anthropic.com/engineering/claude-code-sandboxing)).

   BotDesk already has the plan, compaction and loop guards. It lacks the clean-context helper, notes that carry over between runs, and a real verifier.
2. **Approvals have moved to graded autonomy.** The pattern is fixed allow/ask/deny rules, an AI reviewer for the grey zone in between, a short list of actions that always ask, and approvals answered where people already are: chat cards, Slack, email, `/approve`. A denial carries a reason back to the agent. Examples: Claude Code, Claude in Chrome, OpenAI dots, OpenClaw, OpenHands, Relevance AI, n8n and Lindy.
   - **Where BotDesk is ahead:** its fixed policy (security level × risk class, plus taint) is stricter than most. Vendors themselves say their AI reviewers are no guarantee ([Google](https://support.google.com/gemini/answer/16596215), [Anthropic](https://support.claude.com/en/articles/12902428-use-claude-in-chrome-safely)).
   - **Where it is behind:** BotDesk's approvals live only in the web app, and Deny is a bare "no".
3. **Learning has converged on readable files plus a reviewed "dreaming" pass.** Memory and know-how live in files that both the agent and people can read and edit. A background job turns conversations and corrections into suggested changes, and a person or a second agent reviews them. Examples: Letta MemFS, OpenClaw `MEMORY.md`, Lindy Memory, Claude Managed Agents' "dreaming", Dust's self-improving skills, Devin's knowledge suggestions and Jules's memory. BotDesk has memory, skills and 👍/👎 feedback, but nothing yet connects them. This is the main reason bots elsewhere "get better each week".

**Top 5 ideas for BotDesk** (the full ranked list of 10 is in [section 6](#6-the-10-best-ideas-for-botdesk-ranked-by-impact-for-users)):

1. **Work notes and a clean wrap-up for long tasks (M).** Keep a notes file per task and read it at the start of every run and Continue. Near the limit, wrap up with what was done and what is left.
2. **Bots that learn from corrections (M).** A nightly pass turns 👎 notes, edits and denials into suggested changes to instructions, skills or memory. Nothing changes until an owner accepts.
3. **Richer approvals (S–M).** Deny with a note the bot reads, "reply with instructions" instead of yes/no, a question card with options, and Approve/Deny links in the reminder email.
4. **A research helper with a clean context (M).** A child run of the same bot gets only the brief and read-only tools, and returns a short summary with sources. Up to 3 run in parallel for list-shaped work.
5. **A check before "done" (S).** A cheap second model call checks the answer against the request, the plan and the tool results, and sends the bot back once if something is missing.

---

## 1. Where BotDesk stands today (the baseline)

From [agent-capabilities.md](../product/agent-capabilities.md), the [roadmap](../ROADMAP.md) and the [glossary](../../GLOSSARY.md):

| Area | BotDesk today |
|---|---|
| **Loop** | A LangGraph run graph with a Postgres checkpointer. It shows a plan checklist (`update_plan`), compacts long runs, caps tool results at about 12,000 characters, and has a loop guard (the same call 3 times, or 3 failures in a row). It reminds a silent bot to answer, loads tools on demand (`find_tools`), reads skills (`read_skill`), self-checks through its instructions, runs read-only lookups in parallel, and takes up to 200 steps. **Not yet built:** wrap-up near the limit, a digest of earlier runs, a research helper, or prompt-cache ordering. |
| **Computer** | A per-bot Browser (Local, Steel, Browserbase or Kernel), with take over to sign in. Files go to Local, S3 or Cloudinary. A cloud computer on Orgo is built but has only been tested against a fake Orgo. Bots don't see images yet. |
| **Memory** | mem0 facts per bot, which people can see, edit and delete. Older chat history is kept as a running summary. A Skills library per organization. |
| **Multi-agent** | DMs and groups, @mentions that start runs, handoffs that create tasks (the parent waits for their results), a hop limit, Chief (delegates) and Manager (runs the platform). |
| **Human in the loop** | 3 security levels × 7 risk classes, taint after outside content, and the organization's ceiling. Approval cards appear in the chat and on the Approvals page, with Approve, Edit or Deny. "Always allow" has fixed limits it can never loosen. Approvals expire after 72 h, with an email reminder at 4 h. Budgets per bot and organization, and step/minute limits per task. "Needs attention" when a tool call may have half run. |
| **Triggers** | Routines (cron plus time zone), new Gmail, and webhooks. |
| **Quality** | A real-model eval suite (14 tasks), LangSmith tracing, and 👍/👎 with notes. |
| **Licence and keys** | MIT. Each organization brings its own keys, for any provider, with a backup model. Self-hostable. |

---

## 2. Product by product

### 2.1 Manus (Manus AI; Cue)

| Aspect | What we found |
|---|---|
| **What it is** | A general-purpose agent that works in its own cloud VM. **Manus 2.0** (2026-09-28) adds a Studio workspace, a paid **Cloud Computer** and event-based automations. It also launched **Cue**, a separate app of personal agents, each with its own email, phone number, wallet and computer ([Manus 2.0](https://manus.im/blog/introducing-manus-2-0)). Meta bought Manus in December 2025 ([TechCrunch](https://techcrunch.com/2025/12/29/meta-just-bought-manus-an-ai-startup-everyone-has-been-talking-about) [secondary]). China's planning agency ordered the deal unwound on 2026-04-27 ([NPR](https://npr.org/2026/04/27/g-s1-118892/china-blocks-meta-from-acquiring-ai-startup-manus) [secondary]). We found no confirmation of how that ended. |
| **Agent loop** | The loop is: choose one action, run it in the sandbox, and append the action and its result to the context. A typical task takes about 50 tool calls, and input outweighs output about 100:1. The team's rules ([context engineering](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus), 2025-07-18):<br>- KV-cache hit rate is "the single most important metric". Keep the prompt prefix stable and the context append-only.<br>- **Never add or remove tools mid-task.** Mask them with a state machine instead. Group tools by name prefix (`browser_`, `shell_`).<br>- Rewrite a `todo.md` as you go, so the goals stay at the end of the context.<br>- Leave failed actions and errors in the context, so the model learns from them.<br>- Vary the formatting a little, so the model doesn't copy its own past turns.<br>The 2.0 harness, "Cascade", loads specialised capabilities only when needed. In one test it used 23.2% fewer tokens, ran 28.2% faster and cost 32% less ([Manus 2.0](https://manus.im/blog/introducing-manus-2-0)). |
| **Sub-agents** | **Wide Research** handles list-shaped work. A controller splits it into independent sub-tasks. Each runs as a full Manus instance with its own VM and an empty context, all in parallel. The sub-agents never talk to each other, and the controller merges their results. Manus's reason: in one context, quality slips from about item 6 and items 9 onward get made up. They recommend it for 10 or more items ([Wide Research](https://manus.im/blog/manus-wide-research-solve-context-problem)). Cue agents also hand work to each other in group chats ([Manus 2.0](https://manus.im/blog/introducing-manus-2-0)). |
| **Computer** | Each task runs in a sandbox VM ([context engineering](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)). The paid Cloud Computer "stays up when your laptop closes" ([Manus 2.0](https://manus.im/blog/introducing-manus-2-0)). |
| **Memory** | The file system is "the ultimate context". Compression is reversible: drop a page's text but keep its URL ([context engineering](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)). |
| **Human in the loop** | Spending is capped by a budget you set, and the agent uses only the files, browsers and apps you approved. The launch post describes no per-action approval card ([Manus 2.0](https://manus.im/blog/introducing-manus-2-0)). |
| **Long tasks** | `todo.md` recitation, files as memory, and the always-on Cloud Computer. |
| **Pricing** | Credits. The official page showed no figures when we read it ([pricing](https://manus.im/pricing)). Sacra lists Starter at $39/month (3,900 credits, 2 tasks at once) and Pro at $199/month (19,900 credits, 5 at once) ([Sacra](https://sacra.com/research/manus) [secondary]). Cue is free in early access. |
| **Licence** | Proprietary. |

### 2.2 Devin (Cognition)

| Aspect | What we found |
|---|---|
| **What it is** | An autonomous software engineer that works in **sessions**, each on its own machine. |
| **Agent loop** | **Interactive Planning:** Devin researches the codebase and proposes a plan for you to check before it codes ([docs](https://docs.devin.ai/work-with-devin/interactive-planning.md) (excerpt)). In Slack you can make it wait for plan approval ([release notes](https://docs.devin.ai/release-notes/2024.md) (excerpt)). **Managed Devins:** a coordinator scopes the work and starts child sessions, "each running in its own isolated VM", each with its own prompt, skills and spending limit (ACU). The coordinator messages them, watches their spend, puts them to sleep or ends them, and merges their results. Child sessions start without approval unless you turn off "Auto-approve child sessions" ([advanced capabilities](https://docs.devin.ai/work-with-devin/advanced-capabilities.md)). This is a turn from Cognition's 2025 essay "Don't build multi-agents". The essay warned that sub-agents given only a slice of the task misread it, and that parallel agents "act on conflicting assumptions". It concluded that agents should share full traces ([Cognition](https://cognition.com/blog/dont-build-multi-agents), 2025-06-12). |
| **Computer** | A Shell, a VS Code IDE, a Desktop/Interactive Browser (for CAPTCHAs and MFA), and a **Progress** tab that shows every command, edit and page in one timeline. You can take over ([session tools](https://docs.devin.ai/work-with-devin/devin-session-tools.md)). |
| **Memory** | **Knowledge** entries, each with a *trigger description*. Devin retrieves an entry only when its work matches the trigger. It drafts suggestions from your feedback, and "nothing is saved without your input". Entries can be pinned to a repo. Knowledge is now being folded into Skills ([knowledge](https://docs.devin.ai/product-guides/knowledge)). Successful sessions can be turned into reusable skills (formerly playbooks) ([advanced capabilities](https://docs.devin.ai/work-with-devin/advanced-capabilities.md)). |
| **Human in the loop** | Plan review, approval of child sessions, and take over. |
| **Long tasks** | Sessions can sleep. Scheduled sessions are now "automations" with a Schedule trigger ([scheduled sessions](https://docs.devin.ai/product-guides/scheduled-sessions) (excerpt)). |
| **Pricing** | Free, Pro $20, Max $200, and Teams $80 flat for up to 100 members with a shared credit pool. On-demand credits are charged at API prices ([pricing](https://devin.ai/pricing)). Usage is metered mostly by actions, plus a little VM time ([usage](https://docs.devin.ai/admin/billing/usage) (excerpt)). |
| **Licence** | Proprietary. |

### 2.3 OpenAI: ChatGPT agent, Codex cloud, workspace agents, dots

| Aspect | What we found |
|---|---|
| **ChatGPT agent** (2025-07-17) | It runs on its own virtual computer with a visual browser, a text browser, a terminal, API access and connectors. It merged Operator (acting on sites) with deep research (analysis). It asks before consequential actions such as purchases. Critical tasks like sending email need "Watch Mode". You can take over to log in, and what you type then is not stored. You can interrupt, redirect, or ask for a progress summary, and finished tasks can be made recurring. Pro had 400 messages a month and other paid plans 40. The page is now marked outdated and points to workspace agents and "ChatGPT Work" ([OpenAI](https://openai.com/index/introducing-chatgpt-agent/)). |
| **Codex cloud** | Each task runs in its own cloud sandbox, preloaded with the repo. Repo `AGENTS.md` files tell it how to work. It cites terminal logs and test output as evidence. Tasks take 1–30 minutes and can run in parallel ([launch](https://openai.com/index/introducing-codex/), 2025-05-16). Today, environments have install scripts. Network settings are full access, package managers only, or allowed domains, and secrets are scoped to domains. Tasks keep running while your computer sleeps, and you review the diff and then open a PR ([Codex cloud docs](https://learn.chatgpt.com/docs/cloud)). |
| **Workspace agents** (2026-04-22) | The successor to GPTs. They run on Codex in the cloud, with a workspace for files, code, tools and memory. You build one by describing "the job you want done". They run on a schedule or in Slack. Sensitive steps such as sending email can require approval. Admins get a Compliance API and can suspend agents. Pricing is credit-based from 2026-05-06 ([OpenAI](https://openai.com/index/introducing-workspace-agents-in-chatgpt/)). |
| **dots** (2026-09-29) | Always-on agents with their own cloud computer and browser. They can sign in with saved passwords that the model never sees:<br>- They learn your standards from feedback and keep notes to themselves.<br>- While you are away they do "proactive research" with **read-only** app access.<br>- **Custom Rules** allow, require approval for, or block actions. An auto-review step checks actions that touch your accounts or share information. Some tasks, such as changing a password, always stay with you.<br>- An **Activity View** shows background work and lets you redirect it.<br>- You reach them in ChatGPT, Slack and Teams. You start with one primary dot, and "specialist dots" are in pilots managed through Microsoft Agent 365.<br>- The first dot is included with Pro or Business Premium ([OpenAI](https://openai.com/index/introducing-dots/)). |
| **Long tasks** | dots "work toward goals 24/7" and run several projects at once. Codex tasks run while you sleep. |
| **Licence** | Proprietary. The Codex CLI is Apache-2.0 (see [coding-agents-on-bot-computers.md §3.1](coding-agents-on-bot-computers.md)). |

### 2.4 Anthropic: Claude Code, Cowork, Claude in Chrome, Managed Agents

| Aspect | What we found |
|---|---|
| **Claude Code: loop and sub-agents** | One agent works in your terminal, IDE or a cloud session. **Subagents** each have their own context, a tool allowlist and a choice of model. Built-in ones include *Explore* (read-only search), *Plan* and *general-purpose*. They run in the foreground or background, up to 20 at once by default, nested at most 3 deep. Only the final report comes back to the main conversation. A subagent can keep a persistent memory folder ([subagents](https://code.claude.com/docs/en/sub-agents)). Anthropic's advice is that a subagent "may explore extensively" but returns a summary of about 1,000–2,000 tokens ([context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)). |
| **Claude Code: approvals** | Allow, ask and deny rules, with deny winning, then ask, then allow. Modes are manual, `acceptEdits`, `plan` (read-only), `auto`, `dontAsk` and `bypassPermissions`. In `auto` mode a background classifier checks that each action "aligns with your request". Hooks cannot override deny or ask rules. "Yes, and don't ask again" is saved per command or domain ([permissions](https://code.claude.com/docs/en/permissions)). An OS-level sandbox for files and network cut permission prompts by 84%. In cloud sessions, git credentials stay outside the sandbox behind a proxy that checks each push ([sandboxing](https://www.anthropic.com/engineering/claude-code-sandboxing)). |
| **Claude Code: memory and recovery** | `CLAUDE.md`/`AGENTS.md` files that people write, plus **auto memory** that Claude writes from your corrections. The first 200 lines or 25 KB of its `MEMORY.md` load each session ([memory](https://code.claude.com/docs/en/memory)). **Checkpoints:** `/rewind` restores code, conversation or both, and can summarise from any point ([checkpointing](https://code.claude.com/docs/en/checkpointing)). **Skills** use progressive disclosure: only their names and descriptions load, the body is read when relevant, and extra files only when needed ([Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)). |
| **Long-running harness** (Anthropic research) | Long tasks use two kinds of agent ([harness post](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents), 2025-11-26):<br>- **An initializer agent** writes a JSON feature list (every item "failing"), an `init.sh`, a progress file and a first commit.<br>- **Every later session** reads the progress file and git log, runs a quick end-to-end check, does **one feature**, and tests it in a real browser. It marks the feature passing only after verifying it, then commits.<br>The failures this fixed: declaring victory early, leaving a broken state behind, and marking work done without testing it. |
| **Multi-agent research** | A lead agent plans and saves the plan to memory. It starts subagents with an objective, an output format, tool guidance and boundaries, and they search in parallel. A citation agent attributes sources at the end. The result was 90.2% better than single-agent Opus, at about 15× chat's tokens. Runs resume from checkpoints after errors. An evaluation set can start with about 20 queries and an LLM judge ([Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system), 2025-06-13). |
| **Cowork** | Claude Code's architecture inside the Claude app, with sub-agent coordination, connectors, skills and plugins ([overview](https://claude.com/docs/cowork/overview)):<br>- Tasks run in the cloud in an isolated environment and reach local files and the browser through the desktop app.<br>- Scheduled tasks run in the cloud.<br>- Permanent deletes always ask. Other actions follow Manual, Auto (an automated check) or Skip.<br>- Progress shows step by step, and you can steer mid-task.<br>- Paid plans only ([get started](https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork)).<br>Connector tokens never enter the sandbox, and all traffic goes through a proxy with an allowlist ([architecture](https://support.claude.com/en/articles/14479288-claude-cowork-architecture-overview) (excerpt; the page now redirects to Anthropic's trust portal)). |
| **Claude in Chrome** | Three modes: Manually approve, Automatically approve and Skip. You can allow actions once or always per site. It always asks before downloads, entering sensitive information or granting authorizations. It never makes purchases, creates accounts or follows instructions found in email or web content. The classic side panel proposes a plan for you to approve and asks before deviating from it ([permissions guide](https://support.claude.com/en/articles/12902446-claude-in-chrome-permissions-guide)). Content classifiers scan what comes in, and an action classifier checks each step. Anthropic reports under 0.08% attack success in its internal testing, adding "the risk is not zero" ([safety](https://support.claude.com/en/articles/12902428-use-claude-in-chrome-safely)). |
| **Managed Agents** (API) | Built from agents, environments and sessions ([Anthropic](https://claude.com/blog/building-with-claude-managed-agents), 2026-06-10):<br>- **"Decoupling the brain from the hands":** the harness runs apart from the sandbox, joined by "an append-only log of every model call, tool call, and result". A run survives a dead container, and idle containers are checkpointed.<br>- Credentials live in a vault behind a proxy, never in the sandbox.<br>- "Outcomes" grade work against a rubric, and "Dreaming" is a scheduled pass that curates memories.<br>It is in beta ([docs](https://platform.claude.com/docs/en/managed-agents/overview) (excerpt)), and self-hosted sandboxes were added later ([update](https://claude.com/blog/claude-managed-agents-updates) (excerpt)). |
| **Pricing** | A Claude subscription or an API key ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). Managed Agents bills API usage. |
| **Licence** | Proprietary. Claude Code is "© Anthropic PBC. All rights reserved" ([LICENSE.md](https://github.com/anthropics/claude-code/blob/main/LICENSE.md)). |

### 2.5 Google: Jules, Project Mariner, Gemini Agent

| Aspect | What we found |
|---|---|
| **Jules** | An asynchronous coding agent ([docs](https://jules.google/docs)):<br>- Each task runs in a VM, which clones the repo and installs dependencies. It reads `AGENTS.md`.<br>- It writes a plan that you approve before any code changes, and notifies you when it finishes or needs input.<br>- A **critic agent** reviews every proposed change while it is being written, "much like a human peer reviewer" ([critic](https://jules.google/docs/changelog/2025-08-083.md)).<br>- A **planning critic** reviews auto-approved plans before any code runs. That cut failures by 9.5% ([planning critic](https://jules.google/docs/changelog/2026-01-26-1.md)).<br>- **Memory** stores your preferences and corrections per repo, and you can switch it off per repo ([memory](https://jules.google/docs/changelog/2025-09-30.md)).<br>- Environment snapshots, scheduled tasks, a CLI and an API ([index](https://jules.google/docs/llms.txt)).<br>- Limits: 15, 100 or 300 tasks per day, with 3, 15 or 60 at once (free, AI Pro, AI Ultra) ([limits](https://jules.google/docs/usage-limits.md)). |
| **Project Mariner** | Shut down on 2026-05-04. Its technology moved to Gemini Agent and the Gemini API ([DeepMind](https://deepmind.google/technologies/project-mariner/) (excerpt)). It ran tasks on cloud VMs and could learn a task from a recording ("teach and repeat") ([help](https://support.google.com/labs/answer/16270604) (excerpt)). |
| **Gemini Agent** | It runs in your local Chrome or a remote cloud browser, and code runs on a remote computer. It asks for confirmation before sending messages, deleting data, sharing sensitive information, purchases, submitting web forms and signing in. You can take over or deny, and up to 15 tasks run at once. Usage is compute-based and scales with your Google AI plan. Google calls the confirmations no guarantee against prompt injection ([help](https://support.google.com/gemini/answer/16596215)). Enterprise "coworker agents" get their own Workspace account and email ([9to5Google](https://9to5google.com/2026/10/08/gemini-agent/) [secondary]). |
| **Licence** | Proprietary. |

### 2.6 Lindy

| Aspect | What we found |
|---|---|
| **What it is** | Now mainly "your personal Lindy": an assistant with its own email address and phone number, connected to your email, calendar and tools. It triages, drafts, recaps meetings and runs **Routines**. Agents and Workflows still exist under the sidebar ([home](https://docs.lindy.ai/teammate/home.md)). |
| **Memory** | A file explorer of what Lindy keeps ([memory](https://docs.lindy.ai/teammate/memory.md)):<br>- Its working files, plus skills in `.skills/` (each a `SKILL.md`) and durable knowledge in `.memory/`.<br>- "Every save is a version", and you can restore old versions.<br>- Scopes are Personal, Team and System. Personal overrides Team, which overrides System. |
| **Human in the loop** | Each integration's write actions are set to *Always allow*, *Require approval* or *Don't offer*. Approval comes as **Approve/Deny buttons in the Slack thread**. Only the requester, an owner or an admin can approve. Approve covers one action. Always allow changes the rule, workspace-wide if an owner or admin sets it, otherwise just for that person ([integrations](https://docs.lindy.ai/integrations/overview.md)). |
| **Triggers** | Routines run on a schedule or on events. A plain-English **Smart Filter** stops them firing on everything. A **dry run** works on your real data but sends nothing, posts nothing and writes nothing. Results go to chat, text, a Slack DM, or a phone call ([routines](https://docs.lindy.ai/teammate/routines.md)). |
| **Pricing** | Each paid seat adds credits to a shared pool. An everyday request costs 2–250 credits, and admins can cap each person ([usage](https://docs.lindy.ai/account-billing/usage.md)). |
| **Licence** | Proprietary. |

### 2.7 Relevance AI

| Aspect | What we found |
|---|---|
| **What it is** | Agents and **Workforces**: a canvas of agents joined by edges. An "AI connection" lets an agent decide when to pass work on, and a "next step" is mandatory. Conditional routing is supported ([workforces](https://relevanceai.com/docs/get-started/core-concepts/workforces.md)). The older subagents feature is legacy ([subagents](https://relevanceai.com/docs/build/agents/build-your-agent/agent-settings/subagents.md)). |
| **Human in the loop** | Set **per edge**: *Auto run* (with a "Max auto runs" cap), *Approval required*, or *Let agent decide*. Agents can escalate to a person or another agent. You review the proposed action and its reasoning in the **Task View** and approve, reject or "give guidance". Timeouts can be configured ([approvals](https://relevanceai.com/docs/build/workforces/workforce-features/approvals-and-escalations.md)). |
| **Memory** | Short-term structured fields per conversation, and long-term memory through Save and Delete tools ([memory](https://relevanceai.com/docs/build/agents/build-your-agent/memory.md)). |
| **Triggers and computer** | Integration, schedule, webhook and API triggers. A browser through Airtop steps ([index](https://relevanceai.com/docs/llms.txt)). |
| **Pricing** | Two meters, Actions and vendor credits. Pro $19/month and Team $234/month (billed yearly). Bring your own key from Pro up ([pricing](https://relevanceai.com/docs/get-started/pricing.md)). |
| **Licence** | Proprietary. |

### 2.8 Dust

| Aspect | What we found |
|---|---|
| **What it is** | Team agents built on company data and tools. The default tools include Agent Memory, Computer, Run agent, Wake-ups and Web search ([tools](https://docs.dust.tt/docs/tools)). |
| **Sub-agents** | `run_agent` works in two ways. In the background (the default), a sub-agent with a fresh context answers the main agent. Or the sub-agent takes over the conversation. Up to 3 levels deep, with no approval needed ([run agent](https://docs.dust.tt/docs/run-agent)). |
| **Computer** | A temporary sandbox per agent with 2 vCPU and 2 GB. **No internet by default**, only allowlisted domains. Secrets are never visible to it in plain text. Each command gets 60–120 s, and leftover files are discarded ([computer](https://docs.dust.tt/docs/user-documentation/agents/tools/computer.md)). |
| **Memory** | Private to each user, per agent, up to 16,384 characters. The agent saves, edits and merges entries, and the least recently updated go first when it is full. People can delete entries ([agent memory](https://docs.dust.tt/docs/user-documentation/agents/tools/agent-memory.md)). |
| **Learning** | **Self-improving skills:** each night Dust reviews conversations that used a skill. It uses 👍/👎, comments, corrections and missed tool uses to propose edits. "Nothing changes until an editor accepts it", and admins set a cost cap ([self-improving skills](https://docs.dust.tt/docs/user-documentation/agents/self-improving-skills.md)). |
| **Human in the loop** | Admins set, per tool, whether the agent must ask before acting ([tools](https://docs.dust.tt/docs/tools)). |
| **Triggers** | Schedules and signed webhooks, with a default of 42 webhook runs per 24 h ([triggers](https://docs.dust.tt/docs/triggers) (excerpt)). **Wake-ups:** an agent schedules its own return to a conversation, once or repeating. Limits are one per conversation, up to 31 days ahead, at most every 5 minutes, and 32 runs ([wake-ups](https://docs.dust.tt/docs/user-documentation/agents/tools/wake-ups.md)). |
| **Pricing** | Free (500 credits ever), Pro €24/user/month and Max €120/user/month (billed yearly). API use is $0.01 per credit ([pricing](https://dust.tt/home/pricing)). |
| **Licence** | The `dust-tt/dust` repository was listed as MIT ([ecosyste.ms](https://awesome.ecosyste.ms/projects/github.com%2Fdust-tt%2Fdust) [secondary]). GitHub returned 404 for it on 2026-12-03, so it may no longer be public. |

### 2.9 n8n (AI Agent node and n8n Agents)

| Aspect | What we found |
|---|---|
| **What it is** | Workflow automation with an AI Agent node: a chat model plus tool sub-nodes, where the model picks the tools ([agent node](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent) (excerpt)). The AI Agent Tool node lets one agent call another ([AI Agent Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolaiagent) (excerpt)). **n8n Agents** (2026-09-25) is a new kind of agent described in plain language. It runs from Slack, Telegram, Linear, Discord or a schedule, and uses MCP servers, nodes, whole workflows, skills and knowledge files as tools. Every session is stored for review ([blog](https://blog.n8n.io/introducing-n8n-agents)). |
| **Human in the loop** | A **human review step** sits on the link between the agent and a tool. It can go to n8n Chat, Slack, Discord, Telegram, Teams, Gmail, WhatsApp, Google Chat or Outlook, and need not be the same channel as the chat. The reviewer sees the tool name and its arguments. On deny the tool doesn't run and the AI is told it was rejected. This also works inside sub-agents ([HITL docs](https://docs.n8n.io/build/integrate-ai/ai-examples/human-in-the-loop-for-tools)). In n8n Agents, tools marked sensitive pause for approval ([blog](https://blog.n8n.io/introducing-n8n-agents)). |
| **Memory** | Simple Memory (not for queue mode), Postgres or Redis chat memory ([memory](https://docs.n8n.io/build/integrate-ai/understand-ai-components/how-memory-works) (excerpt)). n8n Agents can carry memory across sessions ([blog](https://blog.n8n.io/introducing-n8n-agents)). |
| **Pricing** | Executions: each agent turn counts as one ([blog](https://blog.n8n.io/introducing-n8n-agents)). |
| **Licence** | **Sustainable Use License**, which is "fair-code", not OSI open source. You may use it for internal business or personal use, and redistribute it only free and non-commercially. `.ee` files need an enterprise licence ([LICENSE.md](https://github.com/n8n-io/n8n/blob/master/LICENSE.md)). BotDesk's licence rule forbids depending on it. |

### 2.10 Zapier Agents

| Aspect | What we found |
|---|---|
| **What it is** | Agents at agents.zapier.com. Each has a trigger, tools (actions across Zapier's apps) and knowledge sources, and you test it before publishing ([create agents](https://help.zapier.com/hc/en-us/articles/24393442652557) (excerpt)). Zapier advises keeping each agent to 3–5 related actions and having agents call one another ([best practices](https://help.zapier.com/hc/en-us/articles/24593355420429)). |
| **Human in the loop** | There are two ways ([approvals](https://help.zapier.com/hc/en-us/articles/41776074420493)):<br>- Write it into the instructions ("ask for my confirmation through [messaging app] before continuing").<br>- Add a **Human in the Loop** step after the Agents step in a Zap. It sends the request by email or Slack.<br>No timeout is documented. |
| **Pricing** | Activities: 400 a month on Free and 1,500 on Pro, with at most 10 or 40 per run ([usage](https://help.zapier.com/hc/en-us/articles/26559132765325) (excerpt)). Pro is about $50/month ([Capterra](https://www.capterra.com/p/10042120/Zapier-Agents/) [secondary]). |
| **Licence** | Proprietary. |

### 2.11 Microsoft Copilot Studio

| Aspect | What we found |
|---|---|
| **Agent loop** | Three **harnesses** ([harnesses](https://learn.microsoft.com/en-us/microsoft-copilot-studio/harnesses-overview), 2026-11):<br>- **Microsoft Copilot harness:** takes a goal, breaks it into steps, retries other paths when a step fails, makes Office files, and has skills, memory and "a secure sandbox" per task.<br>- **Customer Conversation harness:** sub-agents that each have an escalation path to a human.<br>- **Standard harness:** topics and rules. |
| **Multi-agent** | *Child agents* share the parent's context. *Connected agents* are separate, have a setting for whether they receive the chat history, and can be reached over A2A. Microsoft's advice: start with one agent, split only for a different domain, governance or reuse, let one agent answer the user, and tell sub-agents they are sub-agents ([multi-agent patterns](https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/multi-agent-patterns)). |
| **Computer** | **Computer use** works on Windows machines you set up (CUA, GPT or Claude models) ([computer use](https://learn.microsoft.com/en-us/microsoft-copilot-studio/computer-use)):<br>- It runs with the maker's credentials or the end user's. Stored sign-ins live in Power Platform or Azure Key Vault.<br>- An optional allowlist of sites and apps (it blocks actions, not opening), and a "Enforce HTTPS" switch.<br>- **Human supervision** by email when it detects suspicious instructions. The request expires after a set time, and the run stops if nobody answers.<br>- It costs 5 Copilot Credits per step, or 15 with a premium model. |
| **Human in the loop** | In agent flows, **Request for information** pauses and collects a form from a reviewer ([RFI](https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-request-for-information) (excerpt)). There are also multistage approvals, including AI stages ([advanced approvals](https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-advanced-approvals) (excerpt)). |
| **Triggers** | Autonomous triggers on outside events start agents, which then plan ([FAQ](https://learn.microsoft.com/microsoft-copilot-studio/faqs-generative-orchestration) (excerpt)). |
| **Pricing** | Copilot Credits: $200 a month for 25,000, or $0.01 each pay-as-you-go ([licensing guide](https://www.microsoft.com/licensing/guidance/microsoft-copilot-studio) (excerpt)). |
| **Licence** | Proprietary. |

### 2.12 CrewAI (framework and AMP)

| Aspect | What we found |
|---|---|
| **Agent loop** | Crews run as a **sequential** process, where each task's output feeds the next, or a **hierarchical** one. In the hierarchical process a manager model or agent assigns tasks by capability, reviews the outputs and decides whether they are done ([processes](https://docs.crewai.com/en/concepts/processes)). **Flows** wrap crews in event-driven Python (`@start`, `@listen`, `@router`) with typed state. `@persist` saves state to SQLite so a run can resume or fork, and `@human_feedback` pauses for a reviewer ([flows](https://docs.crewai.com/en/concepts/flows)). |
| **Memory** | One `Memory` class backed by LanceDB. The model infers each memory's scope, category and importance, and near-duplicates are merged. Recall blends similarity, recency and importance. Scopes form a tree (`/project/alpha`) and can be limited per agent ([memory](https://docs.crewai.com/en/concepts/memory)). |
| **Pricing** | The framework is free. AMP Basic is free for 50 executions a month, and Enterprise is custom. Both include human input, tracing and guardrails ([pricing](https://www.crewai.com/pricing)). |
| **Licence** | MIT, about 61k stars ([GitHub](https://github.com/crewAIInc/crewAI)). |

### 2.13 OpenHands (open source and Cloud)

| Aspect | What we found |
|---|---|
| **What it is** | An open-source software agent and SDK. **OpenHands Cloud** is the hosted version: you sign in with GitHub, GitLab or Bitbucket, and it connects to Slack and Jira ([Cloud](https://docs.openhands.dev/openhands/usage/cloud/openhands-cloud.md)). |
| **Agent loop** | Conversations are event logs. The **condenser** keeps the first 4 events and a recent tail, and has a cheaper model summarise the middle once there are more than 120 events. It records which events it dropped ([condenser](https://docs.openhands.dev/sdk/arch/condenser.md)). **TaskToolSet** sub-agents each have their own conversation. They can be resumed by task id and run in parallel through a concurrency limit, and the parent sees only their answer ([task tool set](https://docs.openhands.dev/sdk/guides/task-tool-set.md)). Keyword-triggered skills ([index](https://docs.openhands.dev/llms.txt)). |
| **Computer** | Docker, API-based or Cloud sandboxes ([sandboxes](https://docs.openhands.dev/openhands/usage/sandboxes/overview.md) (excerpt)). |
| **Human in the loop** | Confirmation policies: `AlwaysConfirm`, `ConfirmRisky` and `NeverConfirm`. A **security analyzer** (an LLM) rates each action LOW, MEDIUM, HIGH or UNKNOWN. **Rejecting takes a reason that goes back to the agent**, so it can try something safer ([security](https://docs.openhands.dev/sdk/guides/security.md)). |
| **Triggers** | Automations run on a schedule or a webhook. Each runs a prompt (one conversation) or a script that can start several ([automations](https://docs.openhands.dev/openhands/usage/automations/overview.md)). |
| **Pricing** | Self-hosted with your own key is free. In the Cloud, LLM use through OpenHands is charged at cost ([pro subscription](https://docs.all-hands.dev/openhands/usage/cloud/pro-subscription) (excerpt)). Plan prices are unverified. |
| **Licence** | MIT, about 95k stars ([GitHub](https://github.com/OpenHands/OpenHands)). |

### 2.14 Letta

| Aspect | What we found |
|---|---|
| **What it is** | A platform for stateful agents, the former MemGPT ([GitHub](https://github.com/letta-ai/letta)), plus the Letta Code CLI. |
| **Memory** | **MemFS** is "a git-backed memory filesystem" that the agent can inspect and edit, shared across its conversations. **Dreaming:** background sub-agents review recent conversations and "consolidate useful lessons". They run after a set number of steps or on compaction, optionally with a second agent checking the updates. The app shows a memory graph and git history and diffs, and lets you edit `persona.md` ([memory](https://docs.letta.com/configuration/memory/index.md)). Memory blocks can be shared by several agents ([sleep-time agents](https://docs.letta.com/guides/agents/sleep-time-agents) (excerpt)). |
| **Sub-agents** | The `Agent` tool forks the full context by default, or starts clean. Sub-agents run in the background, return a task id at once and notify the main agent when done. The main agent sees only the final answer ([subagents](https://docs.letta.com/configuration/subagents/index.md)). |
| **Human in the loop** | Modes: `unrestricted`, `standard`, `acceptEdits` and `strict`. Allow and deny lists such as `Bash(pnpm test)`. A **memory guard** stops an agent touching another agent's memory, even in unrestricted mode ([permissions](https://docs.letta.com/configuration/permissions/index.md)). |
| **Pricing** | Free (3 agents, your own keys), Pro $20/month with $20 of credits, Teams and Enterprise. Your own keys bypass credits ([pricing](https://docs.letta.com/pricing/index.md)). |
| **Licence** | Apache-2.0, about 26k stars. |

### 2.15 Strong newcomer: OpenClaw

| Aspect | What we found |
|---|---|
| **What it is** | An open-source assistant that runs on your own machine. You talk to it through WhatsApp, Telegram, Slack, Discord, iMessage, Teams and 20+ other channels. A local **Gateway** manages sessions, tools and channels. Model "harnesses" (Claude, Codex, local models) are swappable plugins. It is run by a nonprofit foundation and has no paid tier ([README](https://github.com/openclaw/openclaw)). |
| **Memory** | Plain Markdown files ([memory](https://docs.openclaw.ai/concepts/memory)):<br>- `MEMORY.md` (durable facts) and `USER.md` load each session.<br>- Daily notes `memory/YYYY-MM-DD.md` are found with hybrid search.<br>- **Dreaming** promotes strong signals into `MEMORY.md`, leaves out untrusted candidates, and logs what it did to `DREAMS.md` for you to review.<br>- You can see where each memory came from and delete it. |
| **Proactive work** | The old heartbeat is now an ordinary automation job, every 30 minutes when enabled. When there is nothing to report the agent answers `NO_REPLY` and nothing is sent. Settings `activeHours` and `idleOnly` limit when it runs ([heartbeat](https://docs.openclaw.ai/gateway/heartbeat)). |
| **Human in the loop** | Modes ([permission modes](https://docs.openclaw.ai/gateway/permission-modes)):<br>- Read only.<br>- Ask me: the allowlist is checked first, then a person decides.<br>- **Auto-review:** an LLM reviewer allows, denies with a reason the agent sees, or escalates. Three denials in a row escalate to a person.<br>- Full access, for admins only.<br>Approvals come as native cards in the chat app or `/approve <id> allow-once`. A free-text "yes" doesn't count. |
| **Sandbox** | Tools run **on the host** unless sandboxing is configured ([README](https://github.com/openclaw/openclaw)). A Docker backend exists ([index](https://docs.openclaw.ai/llms.txt)). |
| **Skills** | `SKILL.md` folders shared on ClawHub. Malicious skills have been published there ([clawdocs](https://clawdocs.org/getting-started/core-concepts) [secondary]). |
| **Licence** | MIT, about 396k stars. |

---

## 3. Comparison table

Keeping one agent's thread of context is the norm. "Sub-agents" means helpers with their own context. "Peers" means separate named agents that pass work to each other.

| Product | Loop and planning | Computer / sandbox | Memory | Multi-agent | Approvals | Triggers | Open source |
|---|---|---|---|---|---|---|---|
| **BotDesk** | LangGraph loop, visible plan, compaction, loop guard, on-demand tools, skills | Per-bot browser; Files; Orgo cloud computer (untested for real) | mem0 facts per bot; chat summaries | Peers: mentions, handoffs and tasks, Chief, Manager | Fixed levels × risk classes + taint; chat card + Approvals page; Approve/Edit/Deny | Routines, Gmail, webhooks | MIT |
| **Grok Bot** ([teardown](grok-bot-teardown.md)) | Not documented | One cloud computer per user, shared by all their bots | "Updated memory"; import | Peers: primary bot, group threads, Team Bots | Chat cards; Auto-review; no inbox; 30-min expiry | Routines, Slack, Linear, webhook, Teach a task | No |
| **Manus** | Action loop, `todo.md`, tool masking | VM per task; paid Cloud Computer | Files as context | Wide Research sub-agents; Cue peers | Budgets; approved apps only | Events, schedules | No |
| **Devin** | Interactive planning | VM per session: shell, IDE, browser | Knowledge with triggers; skills from sessions | Managed child Devins | Plan approval; child approval | Automations, Slack | No |
| **OpenAI dots** | Not documented | Own cloud computer and browser | Notes and feedback | Primary dot; specialist dots (pilot) | Custom Rules + auto-review; Activity View | Proactive, read-only | No |
| **Codex cloud** | Repo `AGENTS.md`; evidence from logs and tests | Container per task; network allowlist | `AGENTS.md` | Parallel tasks | Review diff → PR | ChatGPT, Slack | CLI only (Apache-2.0) |
| **Claude Code** | Plan mode; compaction; checkpoints | OS sandbox; cloud sessions | `CLAUDE.md` + auto memory | Subagents (≤20 parallel) | Allow/ask/deny; auto-mode classifier | CLI, IDE, web sessions | No |
| **Claude Cowork** | Claude Code's loop | Cloud sandbox; egress proxy | Skills, plugins | Sub-agents | Manual / Auto / Skip; deletes always ask | Scheduled tasks | No |
| **Claude Managed Agents** | Harness apart from the sandbox; append-only log | Cloud or self-hosted sandbox | Dreaming | Orchestration | Outcomes rubric | API | No |
| **Jules** | Plan → approve; planning critic; code critic | VM per task; snapshots | Per-repo memory from corrections | No | Plan approval | Scheduled tasks, API | No |
| **Gemini Agent** | Not documented | Local Chrome or cloud browser | Google account | Coworker agents (preview) | Confirms sensitive actions | Scheduled | No |
| **Lindy** | Not documented | Not documented | Versioned files; `.skills/`, `.memory/` | Not documented | Per-integration rule; Slack buttons | Routines; dry run | No |
| **Relevance AI** | Workforce canvas | Airtop browser | Short- and long-term | Workforce edges | Per edge: auto / approve / agent decides | Schedule, webhook, API | No |
| **Dust** | Agent + skills | Temporary sandbox, no internet | Per user per agent | `run_agent` (3 deep) | Per-tool ask | Schedules, webhooks, wake-ups | Was MIT; repo may be private now |
| **n8n** | Agent node inside a workflow | Your server | Chat memory nodes | Agent as tool | Review step, 9 channels | Any workflow trigger | Fair-code (not OSI) |
| **Zapier Agents** | Instructions | No | Knowledge sources | Agents call agents | Instruction or HITL step | Zapier triggers | No |
| **Copilot Studio** | Three harnesses | Sandbox; computer use on your machines | Memory (Copilot harness) | Child and connected agents, A2A | RFI forms, multistage approvals | Autonomous triggers | No |
| **CrewAI** | Sequential or hierarchical; Flows | None built in | LanceDB scoped memory | Crews, manager | `@human_feedback` | Your code (AMP not checked) | MIT |
| **OpenHands** | Event log + condenser | Docker / Cloud sandbox | Skills | TaskToolSet | Policies + LLM risk rating; reject with reason | Automations | MIT |
| **Letta** | Stateful agent | Sandboxes | Git-backed MemFS + dreaming | Subagents; shared blocks | Modes + allow/deny | Schedules | Apache-2.0 |
| **OpenClaw** | Gateway agent | Host by default; Docker optional | `MEMORY.md` + daily notes + dreaming | Routing, subagents, A2A | Ask / auto-review / full; `/approve` in chat | Automations (heartbeat) | MIT |

---

## 4. Patterns the best ones share

| # | Pattern | Who shows it | BotDesk today |
|---|---|---|---|
| 1 | **A written plan the agent keeps re-reading.** A todo list or plan in the context, rewritten as it goes; for big tasks, the plan is approved first. | Manus `todo.md` ([1](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)); Jules plan approval + planning critic ([2](https://jules.google/docs/changelog/2026-01-26-1.md)); Devin interactive planning; Claude in Chrome plan approval ([3](https://support.claude.com/en/articles/12902446-claude-in-chrome-permissions-guide)); Anthropic's lead agent saves its plan to memory ([4](https://www.anthropic.com/engineering/multi-agent-research-system)) | **Has it:** `update_plan` checklist. No "approve the plan first" option for big tasks. |
| 2 | **Notes and progress files that outlive one context.** A progress log, feature list, git commits, `NOTES.md`; the next session reads them first. | Anthropic long-running harness ([5](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)) and context engineering ([6](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)); Manus files as memory; Managed Agents append-only session log ([7](https://claude.com/blog/building-with-claude-managed-agents)) | **Partly:** compaction and Continue. Not yet: the digest of earlier runs, or a wrap-up near the limit (both on the roadmap). |
| 3 | **Helpers with a clean context.** A sub-agent explores and returns about 1–2k tokens. Fan-out is for list-shaped work. | Claude Code subagents ([8](https://code.claude.com/docs/en/sub-agents)); Anthropic research (+90.2%, ~15× tokens); Manus Wide Research ([9](https://manus.im/blog/manus-wide-research-solve-context-problem)); Letta, OpenHands, Dust `run_agent`, Devin managed Devins | **Missing:** handoffs go to *other* bots and share the chat. A clean-context helper is on the roadmap, unticked. |
| 4 | **Verification before "done".** A critic, evidence, a rubric, or a real test. | Jules critic and planning critic; Codex cites logs and tests ([10](https://openai.com/index/introducing-codex/)); Managed Agents "outcomes"; Anthropic harness tests in a browser | **Weak:** a self-check in the instructions ("how well depends on the model"). The eval suite runs offline. |
| 5 | **Know-how libraries that grow from use.** Skills with progressive disclosure, plus suggestions mined from feedback that a person approves. | Agent Skills ([11](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)); Devin knowledge suggestions ([12](https://docs.devin.ai/product-guides/knowledge)); Dust self-improving skills ([13](https://docs.dust.tt/docs/user-documentation/agents/self-improving-skills.md)); Jules memory; Lindy `.skills/`; Letta and OpenClaw dreaming | **Half:** Skills library and memory exist. Nothing learns from 👎 notes yet (roadmap item). |
| 6 | **Graded autonomy.** Fixed allow/ask/deny rules, an AI reviewer for the grey zone, and a short always-ask list. | Claude Code auto mode ([14](https://code.claude.com/docs/en/permissions)); Claude in Chrome / Cowork Auto mode; dots Custom Rules + auto-review ([15](https://openai.com/index/introducing-dots/)); OpenClaw Auto-review ([16](https://docs.openclaw.ai/gateway/permission-modes)); OpenHands ConfirmRisky ([17](https://docs.openhands.dev/sdk/guides/security.md)); Relevance "Let agent decide"; Grok Bot Auto-review | **Strong fixed layer** (levels × risk classes, taint, ceiling, always-allow with limits). **No AI reviewer.** |
| 7 | **Approvals where people already are, with a reason on "no".** Inbox, Slack/email buttons, chat cards, `/approve`; deny or "respond" feeds text back to the agent. | LangChain Agent Inbox: accept, edit, respond, ignore ([18](https://github.com/langchain-ai/agent-inbox)); n8n's 9 channels; Lindy Slack buttons with requester/owner/admin rule; Zapier email/Slack; OpenHands reject reason; Microsoft RFI forms | **Has** the chat card and Approvals page with Edit. **Missing:** a reason on Deny, a "reply with instructions" option, a question tool, and approval outside the web app. |
| 8 | **Isolated computer, credentials outside, egress allowlist.** | Managed Agents vault + proxy; Cowork proxy; Claude Code network proxy and git proxy ([19](https://www.anthropic.com/engineering/claude-code-sandboxing)); Dust (no internet by default); Codex domain allowlist; Copilot computer use site allowlist | **Good for plugins** (`ctx.http`: declared hosts only, BotDesk adds the credential). Orgo computers have no egress allowlist yet. |
| 9 | **Durable runs.** An event log, resume after a crash, checkpoints, rewind. | Managed Agents; Anthropic research resume; OpenHands event log; CrewAI `@persist`; Claude Code `/rewind` ([20](https://code.claude.com/docs/en/checkpointing)) | **Has it:** Postgres checkpointer, run events, Continue, "needs attention" for half-run calls. |
| 10 | **Proactive and self-scheduled work.** Heartbeats that stay quiet when there's nothing to say, self-set follow-ups, dry runs. | OpenClaw heartbeat with `NO_REPLY` ([21](https://docs.openclaw.ai/gateway/heartbeat)); Dust wake-ups ([22](https://docs.dust.tt/docs/user-documentation/agents/tools/wake-ups.md)); dots read-only proactive research; Lindy Smart Filter and dry run ([23](https://docs.lindy.ai/teammate/routines.md)) | **Routines, Gmail and webhooks** exist. No self-set follow-up (the glossary already names a "follow-up timer" trigger), no quiet mode, no dry run. |
| 11 | **Visible limits.** Tasks per day, tasks at once, steps per run, cost caps. | ChatGPT agent 40 / 400 messages; Jules 15 / 100 / 300 tasks per day; Gemini Agent 15 at once; Zapier 10 / 40 activities per run; Relevance "Max auto runs"; Devin child spending limits; Dust skill cost caps | **Has it:** budgets per bot and organization, and steps and minutes per task. |
| 12 | **Meeting people in their channels.** | dots (ChatGPT, Slack, Teams); workspace agents (Slack); Lindy (email, text, Slack, phone); Devin (Slack); OpenClaw (WhatsApp, Telegram…); n8n Agents (Slack, Telegram) | **Web app only**, plus email notices. |
| 13 | **Cache-friendly context.** A stable prefix, never removing tools mid-run, cheap summaries. | Manus (KV-cache is the top metric; mask tools, don't remove them); OpenHands condenser on a cheaper model ([24](https://docs.openhands.dev/sdk/arch/condenser.md)) | **Partly:** compaction is cache-aware. But on-demand tools *add* tools mid-run, and prompt ordering for caching is on the roadmap, unticked. |

---

## 5. Gaps: where BotDesk is strong, and what it lacks

### Where BotDesk already does well

| Strength | Compared with |
|---|---|
| **A team of named bots that work together:** DMs, groups, mentions, handoffs with tasks, a hop limit, Chief and Manager. | Most products are one agent (Claude Code, Codex, Jules, Gemini Agent, Lindy) or a workflow canvas (n8n, Relevance, Zapier). Only Grok Bot, Manus Cue and the planned OpenAI specialist dots put several named agents together in chat. |
| **Safety that doesn't rest on a model.** Security level × risk class, taint after outside text, an organization ceiling, and always-allow that can never cover logins, deletes or spending. | Claude in Chrome, Cowork, dots, Grok Bot and OpenClaw lean on AI reviewers. Google and Anthropic both say these are no guarantee. BotDesk's taint rule turns Anthropic's "never follow instructions found in email or web content" into code. |
| **A global Approvals page with Edit.** | Grok Bot has no inbox. Relevance's Task View and LangChain's Agent Inbox are the closest. |
| **Who may approve is enforced.** Member-owned connections and the Manager's actions can only be decided by their owner. | Lindy has the closest rule (requester, owner or admin). |
| **Open source, your own keys, any provider, a backup model.** | Of the products here, only OpenHands, Letta, CrewAI's framework and OpenClaw are open source today (Dust's repository may have gone private). n8n is fair-code, and the rest are closed SaaS, mostly tied to one vendor's models. |
| **Durable runs and honest failure states.** A checkpointer, Continue, and "needs attention" when a call may have half run. | Comparable to Managed Agents' session log. Few products surface the half-run case. |
| **MCP tool snapshots pinned by hash, with a drift diff.** | We found no equivalent in the products reviewed. |
| **Measured with evals and tracing.** | Anthropic recommends starting evals with about 20 cases. BotDesk has 14 real-model tasks. |

### What BotDesk lacks

| Gap | Who has it | Impact |
|---|---|---|
| Notes that carry a long task across runs; a wrap-up near the limit | Anthropic harness, Manus, Managed Agents | Long tasks stall or redo work |
| A clean-context research helper; fan-out for lists | Claude Code, Manus, Letta, OpenHands, Dust, Devin | Context fills with search results; list tasks degrade after a handful of items |
| A verifier or critic pass | Jules, Codex, Managed Agents | Bots say "done" too early |
| Learning from corrections (suggested skill or memory edits) | Dust, Devin, Jules, Letta, OpenClaw, Managed Agents | Bots don't visibly improve |
| Deny with a reason, "reply with instructions", a question card with options | OpenHands, Agent Inbox, Microsoft RFI, Grok Bot question cards, n8n | Every "no" ends the step without guidance |
| Approving from email or Slack; Slack/Teams/Telegram as chat channels | dots, Lindy, n8n, Zapier, Devin, OpenClaw | People must open the web app |
| Self-set follow-ups; routines that stay quiet; dry runs | Dust, OpenClaw, Lindy, dots | Routines are noisy, and checking back later needs a person |
| An AI reviewer for the grey zone | Claude Code, dots, OpenClaw, OpenHands, Grok Bot | More approval cards than needed at "Ask before acting" |
| A live team activity view (who is working, waiting, failed) and a per-run step timeline | Devin Progress tab, dots Activity View, Relevance Task View | Hard to see many bots at once (also gap 4 in the teardown) |
| Prompt caching and a stable tool list | Manus | Higher bills on users' own keys |
| Seeing images (ADR 0018) | Screen-reading agents: ChatGPT agent's visual browser, Copilot Studio computer use, Gemini Agent | Browser and computer work is blind to visuals |

---

## 6. The 10 best ideas for BotDesk, ranked by impact for users

Effort: **S** = a few days, **M** = one to two weeks, **L** = several weeks or a new surface.

| Rank | Idea | Who shows it | Effort | How (one line) |
|---|---|---|---|---|
| 1 | **Work notes and a clean wrap-up for long tasks** | Anthropic harness (progress file, one feature at a time); Manus `todo.md`; Managed Agents log | M (wrap-up alone: S) | Keep a notes file per task or thread in the bot's Files (goal, plan, done, decisions, next), written by `update_plan`. Read it at the start of every run and on Continue. At about 85% of the step or time limit, insert a wrap-up turn that updates the notes and replies with what's done and what's left. |
| 2 | **Bots that learn from corrections** | Dust self-improving skills; Devin knowledge suggestions; Jules memory; Letta/OpenClaw/Managed Agents dreaming | M | A nightly job per bot reads 👎 notes, edited and denied approvals, and corrections in chat. It drafts changes to the bot's instructions, skills or memory and posts them as a "Suggested change" card. Owners accept or reject each one, and nothing changes until accepted. |
| 3 | **Richer approvals and questions** | OpenHands reject reason; Agent Inbox "respond"; Microsoft RFI; Grok Bot question cards; n8n and Lindy channels | S–M | Add a note to Deny (returned to the run as the tool result) and a "Reply with instructions" choice. Add an `ask_person` core tool that pauses the run with options and free text (the `waiting_approval` machinery). Then add signed one-time Approve/Deny links to the reminder email. |
| 4 | **A research helper with a clean context** | Claude Code subagents; Anthropic research system; Manus Wide Research; Letta; OpenHands TaskToolSet | M | A `research` core tool starts a child run of the same bot through the task/handoff plumbing. The child gets only the brief, read-only tools and its own step cap (optionally a cheaper model), and returns a summary of at most about 2k tokens with sources. Allow up to 3 at once, so list-shaped work fans out. |
| 5 | **A check before "done"** | Jules critic and planning critic; Codex evidence; Managed Agents outcomes | S | Before the final answer of a run that used tools, and before a task's result goes back to its parent, one cheap model call checks the answer against the request, the plan and the tool results with a short rubric. If it fails, the bot gets one more round with the critique. |
| 6 | **Slack as a place to talk to bots and approve** | dots; workspace agents; Lindy; Devin; n8n Agents; OpenClaw | L | A Slack plugin maps a Slack DM or channel to a BotDesk thread, @mentions to runs, and approval cards to Slack buttons, all decided by the same `decide()` rules. Check whether Slack's Socket Mode avoids needing a public URL, which matters for the owner, who can't run servers. |
| 7 | **Follow-ups and quiet routines** | Dust wake-ups; OpenClaw `NO_REPLY` heartbeat; Lindy Smart Filter and dry run | S–M | A `follow_up` core tool defers a job that wakes the thread with the bot's note: one per thread, at most 31 days ahead, inside the run's budget. Routines get "Only post when there's something to report" (the bot answers a no-report token) and a **Dry run** where every write tool is forced to draft or deny. |
| 8 | **An AI reviewer that can only tighten** | Claude Code auto mode; dots auto-review; OpenClaw Auto-review; OpenHands analyzer; Grok Bot | M | For each action a policy already allows (above `read`) in a tainted or Autonomous run, one reviewer call checks it fits the person's request. If not, it turns *auto* into *ask* and puts its reason on the card. It never turns *ask* into *auto*: the ADR 0026 limits stay, and loosening would need a new ADR. |
| 9 | **Team activity view and run timeline** | Devin Progress tab; dots Activity View; Relevance Task View | M | One page (also a Manager tool) lists each bot's live state from runs, tasks and approvals: working (with its current plan step), waiting on you, failed, idle, next routine, spend today. Clicking a run shows its tool calls with timings and results. |
| 10 | **Cache-friendly prompts and a stable tool list** | Manus (cache hit rate is the top metric; never remove tools mid-run) | S–M | Order the prompt stable-first (instructions, skills list, tools, then history). Only ever add tools found by `find_tools`, at step boundaries, never remove them. Turn on provider caching where offered, and log the cache-hit rate per run in usage. |

Several of these are already open items under "The agent's working capability" in the [roadmap](../ROADMAP.md): ideas 1, 2, 4 and 10, and parts of 3. This research gives the evidence for their order.

### What not to copy

- **Many parallel agents writing to the same work.** Cognition's warning still holds for writers ([Cognition](https://cognition.com/blog/dont-build-multi-agents)). Keep helpers read-only and keep handoffs for clearly separate jobs. Microsoft's advice is the same: start with one agent and let one agent answer ([patterns](https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/multi-agent-patterns)).
- **Safety that is only a model.** "Skip all approvals" modes, and OpenClaw's default of running tools on the host, suit a personal machine, not a team's bots. BotDesk's fixed policy and ceiling should stay the floor under any AI reviewer.
- **One computer shared by all of a person's bots** (Grok Bot). Keep computers and sign-ins per bot.
- **Huge fan-outs on the user's own key.** Multi-agent research costs about 15× the tokens ([Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)). Show the cost and cap the number of helpers inside the bot's budget.
- **Unvetted skill marketplaces.** ClawHub has had malicious skills ([secondary](https://clawdocs.org/getting-started/core-concepts)), and Anthropic says to audit skills ([Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)). BotDesk's "skills are instructions, never code" rule is right. Imports from skills.sh should show the full text before saving.
- **Fair-code dependencies.** n8n's licence is not open source under BotDesk's licence rule.

### Open questions for the owner

1. Should an AI reviewer ever *loosen* a decision (turn *ask* into *auto*), for example for untainted `write-internal` calls at "Ask before acting"? That needs an ADR. Idea 8 only tightens.
2. Which channel first: Slack (teams), Telegram or WhatsApp (people)? Slack fits BotDesk's "team" story, and every closed competitor has it.
3. Should the notes for long tasks (idea 1) live in the bot's Files, where people can open and edit them as Lindy and Letta do, or in the database next to the run?

---

## Sources

**Manus**
- https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus
- https://manus.im/blog/manus-wide-research-solve-context-problem
- https://manus.im/blog/introducing-manus-2-0
- https://manus.im/pricing
- https://sacra.com/research/manus [secondary]
- https://techcrunch.com/2025/12/29/meta-just-bought-manus-an-ai-startup-everyone-has-been-talking-about [secondary]
- https://npr.org/2026/04/27/g-s1-118892/china-blocks-meta-from-acquiring-ai-startup-manus [secondary]

**Devin (Cognition)**
- https://docs.devin.ai/work-with-devin/advanced-capabilities.md
- https://docs.devin.ai/product-guides/knowledge
- https://docs.devin.ai/work-with-devin/devin-session-tools.md
- https://docs.devin.ai/work-with-devin/interactive-planning.md (excerpt)
- https://docs.devin.ai/release-notes/2024.md (excerpt)
- https://docs.devin.ai/product-guides/scheduled-sessions (excerpt)
- https://docs.devin.ai/admin/billing/usage (excerpt)
- https://devin.ai/pricing
- https://cognition.com/blog/dont-build-multi-agents

**OpenAI**
- https://openai.com/index/introducing-chatgpt-agent/
- https://openai.com/index/introducing-codex/
- https://learn.chatgpt.com/docs/cloud
- https://openai.com/index/introducing-workspace-agents-in-chatgpt/
- https://openai.com/index/introducing-dots/

**Anthropic**
- https://code.claude.com/docs/en/sub-agents
- https://code.claude.com/docs/en/permissions
- https://code.claude.com/docs/en/memory
- https://code.claude.com/docs/en/checkpointing
- https://code.claude.com/docs/en/legal-and-compliance
- https://github.com/anthropics/claude-code/blob/main/LICENSE.md
- https://www.anthropic.com/engineering/claude-code-sandboxing
- https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills
- https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- https://www.anthropic.com/engineering/multi-agent-research-system
- https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- https://claude.com/docs/cowork/overview
- https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork
- https://support.claude.com/en/articles/14479288-claude-cowork-architecture-overview (excerpt; now redirects)
- https://support.claude.com/en/articles/12902446-claude-in-chrome-permissions-guide
- https://support.claude.com/en/articles/12902428-use-claude-in-chrome-safely
- https://claude.com/blog/building-with-claude-managed-agents
- https://platform.claude.com/docs/en/managed-agents/overview (excerpt)
- https://claude.com/blog/claude-managed-agents-updates (excerpt)

**Google**
- https://jules.google/docs
- https://jules.google/docs/llms.txt
- https://jules.google/docs/changelog/2025-08-083.md
- https://jules.google/docs/changelog/2026-01-26-1.md
- https://jules.google/docs/changelog/2025-09-30.md
- https://jules.google/docs/usage-limits.md
- https://deepmind.google/technologies/project-mariner/ (excerpt)
- https://support.google.com/labs/answer/16270604 (excerpt)
- https://support.google.com/gemini/answer/16596215
- https://9to5google.com/2026/10/08/gemini-agent/ [secondary]

**Lindy**
- https://docs.lindy.ai/teammate/home.md
- https://docs.lindy.ai/teammate/memory.md
- https://docs.lindy.ai/integrations/overview.md
- https://docs.lindy.ai/teammate/routines.md
- https://docs.lindy.ai/account-billing/usage.md

**Relevance AI**
- https://relevanceai.com/docs/llms.txt
- https://relevanceai.com/docs/get-started/core-concepts/workforces.md
- https://relevanceai.com/docs/build/workforces/workforce-features/approvals-and-escalations.md
- https://relevanceai.com/docs/build/agents/build-your-agent/memory.md
- https://relevanceai.com/docs/build/agents/build-your-agent/agent-settings/subagents.md
- https://relevanceai.com/docs/get-started/pricing.md

**Dust**
- https://docs.dust.tt/docs/tools
- https://docs.dust.tt/docs/run-agent
- https://docs.dust.tt/docs/user-documentation/agents/tools/computer.md
- https://docs.dust.tt/docs/user-documentation/agents/tools/agent-memory.md
- https://docs.dust.tt/docs/user-documentation/agents/tools/wake-ups.md
- https://docs.dust.tt/docs/user-documentation/agents/self-improving-skills.md
- https://docs.dust.tt/docs/triggers (excerpt)
- https://dust.tt/home/pricing
- https://awesome.ecosyste.ms/projects/github.com%2Fdust-tt%2Fdust [secondary]

**n8n**
- https://docs.n8n.io/build/integrate-ai/ai-examples/human-in-the-loop-for-tools
- https://blog.n8n.io/introducing-n8n-agents
- https://docs.n8n.io/build/integrate-ai/understand-ai-components/how-memory-works (excerpt)
- https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent (excerpt)
- https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolaiagent (excerpt)
- https://github.com/n8n-io/n8n/blob/master/LICENSE.md

**Zapier**
- https://help.zapier.com/hc/en-us/articles/24393442652557 (excerpt)
- https://help.zapier.com/hc/en-us/articles/24593355420429
- https://help.zapier.com/hc/en-us/articles/41776074420493
- https://help.zapier.com/hc/en-us/articles/26559132765325 (excerpt)
- https://www.capterra.com/p/10042120/Zapier-Agents/ [secondary]

**Microsoft**
- https://learn.microsoft.com/en-us/microsoft-copilot-studio/harnesses-overview
- https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/multi-agent-patterns
- https://learn.microsoft.com/en-us/microsoft-copilot-studio/computer-use
- https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-request-for-information (excerpt)
- https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-advanced-approvals (excerpt)
- https://learn.microsoft.com/microsoft-copilot-studio/faqs-generative-orchestration (excerpt)
- https://www.microsoft.com/licensing/guidance/microsoft-copilot-studio (excerpt)

**CrewAI**
- https://docs.crewai.com/en/concepts/processes
- https://docs.crewai.com/en/concepts/flows
- https://docs.crewai.com/en/concepts/memory
- https://www.crewai.com/pricing
- https://github.com/crewAIInc/crewAI (licence and stars read through the GitHub API, 2026-12-03)

**OpenHands**
- https://docs.openhands.dev/llms.txt
- https://docs.openhands.dev/openhands/usage/cloud/openhands-cloud.md
- https://docs.openhands.dev/sdk/arch/condenser.md
- https://docs.openhands.dev/sdk/guides/security.md
- https://docs.openhands.dev/sdk/guides/task-tool-set.md
- https://docs.openhands.dev/openhands/usage/automations/overview.md
- https://docs.openhands.dev/openhands/usage/sandboxes/overview.md (excerpt)
- https://docs.all-hands.dev/openhands/usage/cloud/pro-subscription (excerpt)
- https://github.com/OpenHands/OpenHands (GitHub API, 2026-12-03)

**Letta**
- https://docs.letta.com/configuration/memory/index.md
- https://docs.letta.com/configuration/subagents/index.md
- https://docs.letta.com/configuration/permissions/index.md
- https://docs.letta.com/pricing/index.md
- https://docs.letta.com/guides/agents/sleep-time-agents (excerpt)
- https://github.com/letta-ai/letta (GitHub API, 2026-12-03)

**OpenClaw**
- https://github.com/openclaw/openclaw (README; GitHub API, 2026-12-03)
- https://docs.openclaw.ai/llms.txt
- https://docs.openclaw.ai/concepts/memory
- https://docs.openclaw.ai/gateway/heartbeat
- https://docs.openclaw.ai/gateway/permission-modes
- https://clawdocs.org/getting-started/core-concepts [secondary]

**Other**
- https://github.com/langchain-ai/agent-inbox (MIT; interrupt schema with accept, edit, respond, ignore)

**BotDesk's own docs**
- [agent-capabilities.md](../product/agent-capabilities.md), [ROADMAP.md](../ROADMAP.md), [GLOSSARY.md](../../GLOSSARY.md), [grok-bot-teardown.md](grok-bot-teardown.md), [competitors.md](competitors.md), [agent-memory.md](agent-memory.md), [coding-agents-on-bot-computers.md](coding-agents-on-bot-computers.md)
