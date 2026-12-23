# Pictures of every screen

For looking at the app without running it: the demo app on a computer and a phone, light and dark. They check nothing; [`e2e`](../e2e) does that.

**On GitHub:** every push to a `next/*` branch that changes the web app takes them ("Pictures" workflow), and you can start it by hand for any branch. Download them into a folder:

```bash
gh run list --workflow Pictures --branch <branch> --limit 1
gh run download <run id> --name pictures --dir <folder>
```

**On your machine:** `pnpm --filter @botdesk/web pictures` writes them to `apps/web/pictures/output/`. Only some of them: `SCREENS="home chat" pnpm …` takes the ones whose name starts with these words.

A new screen, or a state worth seeing, gets a line in [`screens.ts`](screens.ts).
