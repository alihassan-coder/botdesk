# 0025: Skills: a shared library of know-how that any bot can be given

- Status: accepted (owner asked for it on 2026-12-01: "give me option to give the skills to any bot according to my task", "see skills.sh", "store the skills in a shared place"; the design is mine)
- Date: 2026-12-01
- Based on: [ADR 0024](0024-on-demand-tools.md) (load what a task needs, when it needs it), [ADR 0004](0004-agent-runtime-and-safety.md) (every tool call meets the policy)

## Context

Bots know only their instructions. A team has ways of working ("how we write LinkedIn posts", "how we ship a fix") that more than one bot needs, and the open [Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) format already packages that know-how as a folder: `SKILL.md` (frontmatter `name` and `description`, then the instructions) plus reference files. [skills.sh](https://skills.sh) (Vercel) lists thousands of them, with a public search (`GET /api/search?q=`) and download (`GET /api/download/{owner}/{repo}/{skill}` → every file of the folder).

## Decision

1. **One Skills library per organization**, the shared place: each skill is kept once, in the Agent Skills folder format (its files, `SKILL.md` first), so it moves to and from skills.sh, Claude Code and other tools unchanged. Kept in the database (text files only, 512 KB per skill), so it's fast, private to the organization and goes with its backups.
2. **Any bot can be given any skill**: a bot's **Skills** tab switches the library's skills on for it, like its Tools. A skill can be on for many bots.
3. **Adding skills** is for owners and admins: write a new one (name, when to use it, instructions), or **find one on skills.sh**: search, preview every file, then import. The preview is what's imported (BotDesk downloads it again and refuses it if it changed). Imported skills are BotDesk's own copy: nothing updates them behind your back.
4. **Progressive disclosure, as for tools**: a bot's system prompt lists its skills by name and description only. When a task matches one, the bot calls `read_skill(name)` for its instructions, and `read_skill(name, file)` for a reference file the instructions point to. Answered inside the run's graph like `find_tools`: it changes nothing, needs no approval and only reads the bot's own skills.
5. **Skills are instructions, not code.** Their text is trusted like a bot's instructions, because an owner or admin chose it (and saw it first). Scripts in a skill are kept as text and never run; whatever a skill asks for still goes through the bot's tools and the policy: approvals, security level and taint are unchanged.

## Considered options

- **Skills as files in the shared Files folder** (`botdesk/_shared/skills/`): browsable, but every run would list and read storage (S3 or disk) for the skill list, and assignment per bot would need a second place anyway. The database keeps the folder format without that cost; exporting a skill as files can come later.
- **Pasting skills into bot instructions**: no reuse across bots, and every message carries every skill in full.
- **Running `npx skills add` on the server**: installs into a coding agent's folders, not an organization's library, and runs third-party code paths on the server.

## Consequences

- A bad skill can mislead a bot like bad instructions can; it can't skip an approval. The preview before import, and only owners and admins adding skills, are the guard.
- A skill's own `evals` files (some skills.sh skills have them) are kept, for the evaluation work to come.
