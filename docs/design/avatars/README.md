# Bot characters

Chosen on 2026-12-08 (round 3). Every bot is a character: a flat, bold shape in its own colour, with two eyes cut out of it and the logo's online light as its status.

- **Live page:** [explore.html](explore.html) (open it in a browser and move the pointer). Renders: `hero.png`, `faces.png`, `trick.png`, `team.png`, `app.png`, `maker.png`, made by `node docs/design/avatars/tools/render.mjs [section]` from the repo root.
- **Code:** [`packages/characters`](../../../packages/characters) (`@botdesk/characters`). The app's `BotAvatar` and the landing page use it. The design page above is the sketch it was built from.

## How it works

- **The body** is one flat shape from a set of ten (squircle, cookie, drop, arch, gem, clover, star, capsule, pebble, peak). A bot gets its shape from its name; its colour is the one picked when it was hired.
- **The eyes** are holes, so they always show what's behind the bot, on light and dark alike. They sit on an invisible ball inside the body: when the head turns, they slide around the ball and the eye moving away gets narrower. That is the whole 3D effect; nothing else is 3D.
- **The face shows the mood:** ready (looks at you), thinking (eyes up), working (eyes scan like reading), needs your approval (big eyes, head tilted), done (happy eyes), sleeping (closed), needs attention (worried).
- **The online light** is the status, in the app's status colours (`--bot-light-*` in `apps/web/src/app/globals.css`). It sits in a cut-out ring, as on the logo's o.
- **Life:** blinks, slow glances when idle, eyes that follow the pointer, and a random reaction on hover (never the same twice in a row). A change of mood or shape happens during a blink, so it never jumps. One animation loop serves every bot on the page and stops when none is on screen; with reduced motion they hold still. Small sizes (lists) only blink and show their mood.

## What the rejected rounds taught

- **Round 1** (flat icons: the logo's o with eyes, dot grids, desk objects, letter tiles) was rejected: icons don't feel like teammates.
- **Round 2** (plush felt characters with a fur texture) was rejected as comic. Texture and cartoon bounce made them childish.
- **What worked:** a crisp flat shape plus a face that moves like a living head. The idea came from studying how OpenBot's avatars move ([research](../../research/openbot.md)); its art recreates another product's mascot, so we learned the technique and wrote our own shapes, eyes, light and code.
