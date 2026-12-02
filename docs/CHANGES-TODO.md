# Changes to make

Changes the owner asked for, written down to build later. Tick each one when it's done.

## Chat

- [x] **Show queued messages, with "Send now".** Done: your waiting message says "Queued: … answers it after this task", and Send now (`POST /runs/{id}/send-now`) has the working bot read it at its next step. When someone presses Alt+Enter while a bot is
      working, the message goes to the queue (ADR 0022, `features/threads/composer.tsx`), but the
      screen doesn't show it. Show each queued message in the thread, marked as waiting in the
      queue (for example "Queued: sends when the bot finishes"), with a **Send now** button that
      sends it at once instead of waiting.
- [x] **Switching chats while a bot works.** Checked: a test runs two bots in two chats at once (`store.api.test.ts`, "two bots at once"): each reply lands in its own chat, statuses stay right, nothing mixes. Nothing needed fixing. Give one bot a prompt, then move to another bot or
      thread and give that one a prompt too. Make sure both work correctly: the first bot keeps
      working in the background and its reply lands in its own thread, nothing mixes between
      the two, and coming back to the first thread shows its progress and reply. Test it end to
      end and fix what breaks.
- [x] **Links in messages are clickable.** Done: http(s) and www. addresses in people's messages are links (new tab); bots' replies already were. When a message someone sends to a bot has a link in
      it, show the link in a link colour (the theme's link/primary colour, readable in light and
      dark) and make it clickable. It opens in a new tab (`target="_blank"`,
      `rel="noopener noreferrer"`).

## Bots

- [x] **Settings changed during a run apply at once.** Done: the bot's level, name, instructions and models are read again before every step (`run_service.bot_now`); its tools and approval rules already were. If someone changes a bot's settings
      while it is working (its security level, such as Full access, its tools, model or
      instructions), the run picks up the new settings from its next step, not only on the next
      run. Making a bot stricter must apply right away, so a run never keeps more access than the
      bot now has.

## Cloud computers

- [x] **`computer.inspect` refuses commands joined with `&&` or `;`.** Done ([ADR 0028](adr/0028-chained-read-only-commands.md)): chains of reads with `&&`, `||` and `;` run, `cd` works in a chain, `&` is still refused. A bot on an Orgo cloud computer
      got: "Only one command, or several joined by pipes (|): no ;, && or &. Use computer.run for
      it". Why: `computer.inspect` runs read-only commands without asking anyone, so it allows
      only one command or a pipe (`apps/api/src/computers/commands.py:242`, ADR 0020 §4). Models
      often write `cd app && ls` or `ls; cat x`, so they hit this refusal and waste a step, or
      move to `computer.run`, which may ask a person to approve a harmless read. Fix:
      - allow `&&` and `;` between commands when every command passes the read-only allowlist
        (still refuse `&`, which runs in the background, and anything else not allowed);
      - treat a leading `cd <dir> &&` as the `cwd` argument;
      - say in the tool's description to use `cwd` instead of `cd`, and one command or pipes.
- [ ] **Watch the Orgo computer live while the bot works.** Today we don't see the bot working
      live. Why: BotDesk never uses Orgo's own live view (VNC), because its password must not
      reach the browser (`computers/orgo.py`). Instead the web asks for a still picture of the
      screen about once a second (`features/computer/use-computer-screen.ts`), and shows it only in
      the bot's Computer section (`bot-cloud-computer.tsx`), not in the chat where the run is.
      Fix:
      - ~~show the live screen in the thread while a run uses the computer~~ done: **Watch** in the chat's
        header while a cloud bot works opens its live screen (with Take over) in a side panel;
      - for real smooth video, pass Orgo's VNC stream through our API (a WebSocket proxy, the
        password stays on the server) and show it with noVNC (MPL-2.0: check the licence first),
        keeping the 1-second pictures as the fallback.

## Agent

- [ ] **Improve the agent overall.** Review the whole agent (`apps/api/src/runtime/`: graph,
      prompt, tool pipeline, tool search, guard rails; `plugins/`; memory) and make bots answer
      better, use tools better and fail less. Use the real-model evals (`apps/api/evals/`) to measure
      before and after each change, so "better" is a number, not a feeling. Known starting
      points:
      - research works out of the box: load `brave-search` by default (`PLUGINS` in both
        `.env.example` files) and ship a browser in the Docker image, so a new bot can search
        and read the web (`brave-search` is on by default now, and installed with the API; the browser in
        Docker is still open);
      - when a tool refuses or fails, the bot reads why and tries the right way once, instead of
        stopping or repeating the same call (see the `computer.inspect` item above);
      - check the system prompt and tool descriptions are short and clear, and that the bot says
        plainly what it did and didn't do;
      - LangSmith tracing (already on the roadmap) to see where runs go wrong.

- [x] **A Manager bot that runs the platform for you.** Done ([ADR 0029](adr/0029-manager-bot-platform-tools.md)): hire **Manager** in the Marketplace. It reads the team (bots, settings, tools, routines, approvals, spend) and changes it (create and edit bots, tools, security level, budget, routines, deletes), as the person who asked; changes ask at Ask before acting, giving power, spending and deleting always ask, and it never changes itself.
      you: create and set up bots, change their settings and tools, make and change routines,
      check runs, approvals and usage, and tidy up. Today the Chief only splits work between
      bots (`team.handoff`, ADR 0014); it can't change the platform itself. Build it the same
      way as the Chief: an ordinary bot with the same settings as every other bot (security
      level, tools, model, instructions), plus a core plugin of BotDesk tools (`platform.*`) that
      call the app's own services. Each tool has a risk class like any other, so changes ask a
      person first at "Ask before acting", and the bot can only do what the person who asked is
      allowed to do (their role in the organization). Needs an ADR first.

## Models

- [ ] **Use an AI subscription instead of an API key.** Let people sign in with the ChatGPT or
      Claude subscription they already pay for (Plus, Pro, Max), so bots run on it instead of
      only on API keys (Settings → Models & keys). First check each provider's terms: a
      subscription may only be allowed in that provider's own apps. Build it only for the
      providers that allow it.
