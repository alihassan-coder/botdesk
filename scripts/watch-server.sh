#!/usr/bin/env bash
# Is the public server answering, and is its worker running? Without a worker the site looks fine but
# no bot replies. One GitHub issue is open while something is down: opening it emails its assignee,
# and it's closed when the server is back. Run by .github/workflows/watch-server.yml.
# Where the worker sleeps (ADR 0061), the worker check itself has it switched on when work was left lying: the next
# try then finds it there.
#
#   SERVER_URL     https://… (no trailing slash)
#   ASSIGNEE       the GitHub user to tell
#   TRIES, PAUSE   how many checks must fail in a row, and the seconds between them (a deploy or a
#                  network blip isn't an outage)
#   GH_REPO, GH_TOKEN   for `gh`
set -euo pipefail

LABEL=server-down
TRIES=${TRIES:-3}
PAUSE=${PAUSE:-60}

# ok, site (nothing answers), database (the API is there, its database isn't), worker (no bot can reply)
# or unclear (the worker check itself failed, which happens when the queue's own database address is broken).
check() {
  local answer
  if ! curl -fsS -m 20 -o /dev/null "$SERVER_URL/api/v1/health" 2>/dev/null; then echo site; return; fi
  answer=$(curl -sS -m 20 -w '\n%{http_code}' "$SERVER_URL/api/v1/health/database" 2>/dev/null || true)
  case "$answer" in
    *$'\n200' | *$'\n404') ;; # 404: a server from before this route, whose /health asked the database
    *) echo database; return ;;
  esac
  answer=$(curl -sS -m 40 -w '\n%{http_code}' "$SERVER_URL/api/v1/health/worker" 2>/dev/null || true)
  case "$answer" in
    *'"worker_stopped"'*) echo worker ;;
    *$'\n200' | *$'\n404') echo ok ;; # 404: a server from before this route
    *) echo unclear ;;
  esac
}

for ((try = 1; try <= TRIES; try++)); do
  state=$(check)
  echo "Check $try of $TRIES: $state"
  if [ "$state" = ok ] || [ "$try" = "$TRIES" ]; then break; fi
  sleep "$PAUSE"
done

open=$(gh issue list --label "$LABEL" --state open --limit 1 --json number --jq '.[0].number // empty')

if [ "$state" = ok ]; then
  if [ -n "$open" ]; then gh issue close "$open" --comment "The server is back: the site answers and bots can reply."; fi
  exit 0
fi

if [ -n "$open" ]; then echo "Issue $open is already open."; exit 0; fi

if [ "$state" = site ]; then
  title="The public server isn't answering"
  body="$SERVER_URL/api/v1/health didn't answer $TRIES times in a row, so nobody can use BotDesk there.

Look at the project's latest deployment and its logs on Vercel, then at the database on Neon (a used-up monthly allowance stops it)."
elif [ "$state" = database ]; then
  title="The public server's database isn't answering"
  body="The site is there, but $SERVER_URL/api/v1/health/database failed $TRIES times in a row. People see \"BotDesk's database isn't answering\", and nothing is lost.

Look at the project on Neon: a used-up monthly allowance stops the database until the next billing period."
elif [ "$state" = unclear ]; then
  title="Can't tell whether bots can reply"
  body="The site answers, but $SERVER_URL/api/v1/health/worker failed $TRIES times in a row. That check uses the job queue's own database address (DATABASE_URL_DIRECT), and so does the worker, so bots probably can't reply.

Look at the API's logs on Vercel and at DATABASE_URL_DIRECT."
else
  title="Bots are paused: the worker has stopped"
  body="The site answers, but no worker is running, so messages are saved and no bot replies. People see \"Bots are paused right now\" in their chat.

On Vercel, open the project's Daemons tab. On the free plan the worker stops when the month's allowance runs out, until the 1st of the next month or an upgrade."
fi
gh label create "$LABEL" --color B60205 --description "The public server or its worker is down" --force
gh issue create --title "$title" --body "$body

This issue closes by itself when the server is back." --label "$LABEL" --assignee "$ASSIGNEE"
