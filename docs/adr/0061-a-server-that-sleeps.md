# ADR 0061: A server that sleeps

Status: accepted, 2026-12-26, with the four changes under [What was decided on top](#what-was-decided-on-top). **Built up to the pages (steps 1, 2 and the first half of 3), and off:** nobody has seen it on a real server yet, so [step 0](#building-it) comes before `WORKER_SLEEPS=true`. The doorbell isn't built. What building changed is under [Corrected while building](#corrected-while-building). Builds on [ADR 0032](0032-public-server-on-vercel.md) (the public server), [ADR 0013](0013-the-job-queue-lands.md) (the job queue), [ADR 0004](0004-agent-runtime-and-safety.md) (unknown outcomes) and [ADR 0040](0040-local-turns-wait-and-resume.md) (local turns wait). The facts, with their sources, are in [a server that sleeps](../research/a-server-that-sleeps.md).

## Context

The public server has been down since 2026-12-24: the free database's hours were used up. The worker asks the database for jobs every 10 seconds, so it never slept. The worker's own free memory lasts about 17.5 days a month too.

We want a server that costs nothing while nobody uses it, wakes within seconds and lasts the whole month for a few small teams, without paying. Self-hosting with a worker that's always on must work as it does now.

There are three budgets a month:

| Budget | Free | Today, always on | When it's used up |
|---|---|---|---|
| Database (Neon), at 0.25 CU | 100 CU-hours = 400 hours | 720 hours | Everything stops until the next period |
| Worker (Vercel daemon), at 1 GiB | 420 GB-hours = 420 hours | 720 hours | Bots stop until the 1st |
| API (Vercel functions), at 2 GB | 360 GB-hours = 180 hours | an open chat or a laptop's app counts all the time | **The whole site is paused, usually for 30 days, and doesn't come back by itself** |

## Decision

**The worker stays as it is, but it's only there when there's work.** Saving a job switches the daemon from 0 to 1 instance. When nothing is left and nothing is due soon, the worker sets an alarm for the next thing that's due and switches itself to 0. The database then falls asleep by itself five minutes later.

**Pages and desktop apps stop asking when nothing happens.** Otherwise they'd keep the database and the API awake without any worker.

Nothing changes in how a run works: no time limit, no cutting into pieces, no public address for the work.

### Waking up

- `WakingQueue` stands around today's queue. When a job is saved in a transaction, it waits until that transaction is committed and then makes sure the worker is awake. A transaction that's rolled back wakes nobody.
- There's one row, `worker_state`: awake or asleep, since when, and the time of the next alarm. To wake, BotDesk locks the row. Only if it says asleep, or there's been no heartbeat for 60 seconds, does it ask Vercel for 1 instance and write "waking".
- The person sees "Waking up…" at the bot's name until the run starts.

### Falling asleep

The worker is quiet when no job is running, none is waiting and none is due in the next 10 minutes. After 5 quiet minutes (1 minute when it only woke for timed work), it does this while it holds the lock on the row:

1. It looks once more for jobs, and finds the time of the next thing that's due.
2. It sets the alarm for one minute before.
3. It asks Vercel for 0 instances and writes "asleep".

If any step fails, it stays awake and tries again a minute later. That costs hours, but loses nothing.

### Timed work

- **Each task that runs every few minutes says when it's next needed.** `@JOBS.task(..., cron=..., next_due=...)` names a small query beside the one that finds what's due: the next approval that expires or needs a reminder, task that runs out, routine, follow-up, waiting local turn, away email, idle computer, and job with a later time. The earliest one is the alarm. A test refuses a new timed task that names none, unless it's marked as daily.
- **The alarm is a delayed Queue message.** A small function in the web app, which only Vercel's queue can call, receives it and asks for 1 instance. Two alarms for the same minute are one message. An alarm can't be taken back, so one that's no longer needed wakes the worker for a minute and does nothing else.
- **A safety net wakes the worker four times a day** (a static Schedule on the same queue topic). The daily cleaning runs then, and anything whose alarm was lost runs at most six hours late.
- **Mail is checked every hour while the server sleeps**, for all bots at the same time, and every minute while the worker is awake anyway. A setting changes the hour. Telling us at once (Gmail's push) is a later step.

### Quiet pages, quiet laptops

- **A chat's live stream is open while a bot is working and for two minutes after.** Then the page closes it and opens it again when the person touches the page or comes back to it, or when a notification arrives. A page that nobody touches doesn't show a colleague's new message until then.
- The other questions a page asks on its own (approvals, chat list, "is the worker there?") follow the same rule, also in the desktop app's hidden window.
- **The desktop app gets a doorbell.** Today it waits at the server's door all day. On the sleeping server it asks "did it ring?" every 30 seconds, and the answer comes from a Queue topic of that computer, without the database. Only when it rang, or when its own window sent something, does it come in and ask for work as today, for two minutes. Ringing wakes a laptop's bot within 30 seconds.
- A server that's always on says "wait at the door" and everything stays as it is.
- The API asks the database nothing when nobody needs it, and its live-events connection exists only while a stream is open. (*Corrected while building, 2026-12-26:* a connection that lies idle in a pool isn't renewed by itself, and doesn't keep the database awake. So the pools stay as they are, except that a process without a worker opens none for the queue at its start.)

### Health and "Bots are paused"

- `/health` answers without the database. A new `/health/database` asks it; the deploy uses that one.
- `/health/worker` calls a sleeping worker healthy. It answers `worker_stopped` when a job has been due for more than two minutes and no worker has a heartbeat, or when the last attempt to wake it failed. "Bots are paused right now" means exactly that.
- The page asks only when a message has waited for 15 seconds, and then once a minute, as on every other server.
- A wake that failed, or a job that has waited for two minutes, means that the worker is missed. Whoever asks `/health/worker` then has it switched on, once a minute at most. So `watch-server.yml` repairs it too when no page is open. The first one also covers what no job waits for, such as a routine made for ten minutes from now. An open chat tries again within seconds.
- `watch-server.yml` asks four times a day instead of 48. In truth it was already only four or five times: GitHub runs it late.

## What happens when

| | |
|---|---|
| **Two wakes come at once** | The row's lock puts them in order, and asking for 1 instance twice is still one. |
| **A job is saved while the worker falls asleep** | The API commits the job first and locks the row second. Either the worker sees the job and stays, or the API sees "asleep" and wakes it. |
| **An alarm rings while the worker falls asleep** | The alarm doesn't take the lock, so its "1" can be overtaken by the worker's "0". That loses nothing: the worker had just looked for everything due in the next 10 minutes and would have stayed. |
| **A wake is lost** (the API dies in between, Vercel doesn't answer) | The person's open page notices after 10 seconds that the run hasn't started, and its stream wakes again. For timed work, the queue delivers again until it's received; behind that stands the safety net. |
| **A run is cut off in the middle of a tool call** | As today. We never switch off while a job runs. If Vercel replaces the machine or it crashes, the run goes on from its last checkpoint, and a tool call without a known result stops for a person: never done twice, never said to be undone. |
| **The worker's month is used up** | Bots are paused until the 1st, as today, and the page says so. |
| **A person watches live** | The stream stays open while the bot works. After 300 seconds Vercel ends it, and the page goes on from the last event, as today. |
| **Stop, cancel** | A run that's working has a worker, so Stop reaches it as today. One that still waits for the worker to wake is cancelled in the database. |
| **An approval waits for hours** | It holds no job, so the server sleeps. The answer saves a job and wakes it. Its reminder and its end are alarms. |
| **A local turn waits for a computer** | It's a row in the database (ADR 0040), so the server sleeps. Coming back is a request and wakes what's needed; giving up is an alarm. While a computer works on a turn, the worker stays awake. |
| **An old desktop app that still waits at the door** | It's refused before the database is asked, so it shows as offline until it's updated. |
| **A deployment while the worker sleeps** | The 0 stays. The check after the deploy asks `/health/worker`, and the API sees that this version hasn't rehearsed yet and has it switched on. When Vercel refuses, the deploy fails and says what to do. |

## What an attacker can do

- **There's no address for the work.** The function that receives the alarms can only be called by Vercel's queue. On other servers it answers 404.
- **Keeping us awake costs an attacker one question every five minutes** when it reaches the database. So requests without a session or token are refused before the database and sign-in attempts get a limit for each address. The public health checks stay open, because the watcher and the deploy need them; a firewall rule (step 5 of [Switching it on](#switching-it-on)) caps how often one address may ask, but can't stop one that asks every five minutes. A person with an account can still use up the month, as today.
- **The Vercel token is the new danger.** It can be limited to this one project, but not to "start and stop the worker": who has it can put new code on the server and read its settings. It stands beside secrets of the same weight (the database's address, the encryption key), in the same processes. It's never logged, never reaches a bot, and one file uses it. When it's about to end, an issue is opened two weeks before.
- **The doorbell's ticket** is signed, for one computer and one day. It only says whether it rang. Everything else needs the computer's real token, which is checked as today.

## Numbers

For a month of 30 days with 22 working days. Free: **400 hours** of database, **420 GB-hours** of worker, **360 GB-hours** of API.

| | Database | Worker | API |
|---|---|---|---|
| *Today, whoever uses it* | *720 h* | *720* | *depends* |
| Nobody | 12 h | 2 | 1 |
| One person, an hour a day | 47 h | 34 | 32 |
| … and mail checked every hour | 126 h | 57 | 32 |
| Two teams of three, ten routines a day each, mail every hour | 252 h | 162 | 127 |
| Three such teams | 307 h | 203 | 173 |
| **Five such teams, no mail** | **352 h** | **252** | **246** |
| Five such teams with mail | 395 h | 264 | 246 |
| *One laptop with the app open ten hours a day, today* | *720 h (302 without the worker)* | *720* | *600* |
| The same with the doorbell, ten local turns a day | 62 h | 34 | 11 |

**So it lasts the month for three small teams with room to spare. Five fit on paper, with nothing left for a bad day.** By then the honest answer is Neon's Launch plan: about $9 a month for the same hours.

What we assumed:

- The database is fixed at 0.25 CU and sleeps 5 minutes after the last question. If it may grow to 2 CU, the hours go up to eight times faster.
- The worker needs 30 seconds to start (a guess) and waits 5 minutes after a person's work, 1 minute after timed work. A routine's run takes 2 minutes. Looking for due work or mail takes 30 seconds, whatever the number of mailboxes.
- A person's hour is a full hour in the chat, with the stream open for half of it. All teams work within the same ten hours. Each hour falls at a random time in them, so they overlap: 15 people keep 8 of the 10 hours busy. Teams in different time zones need more.
- Ten routines a day means ten for each team, 50 for five. Half of them run outside working hours, each alone. With ten for all five teams together, the database needs 244 hours instead of 352.
- Several open streams share one instance of the API. If they don't, five teams need 340 of the 360 GB-hours.
- A question from the doorbell takes 0.3 seconds.
- Active CPU isn't in the table, because nobody has measured our worker's start. Five teams mean about 1,150 starts, which allows 15 seconds of CPU each before the 5 hours are gone, and that without the work itself.

## The ways we compared

| | A. Work address | **B. Worker on demand** | C. Worker in a Sandbox | D. Pay |
|---|---|---|---|---|
| What | A job calls an address of our own API that works until the queue is empty | The daemon goes from 0 to 1 and back | Vercel starts our image in a sandbox for each stretch of work | Neon Launch and Vercel Pro |
| Longest work | 300 s, then hand over | No limit | 45 min, then hand over | No limit |
| Tools of 600 s | Impossible | As today | As today | As today |
| Budget | The API's 180 hours, shared with the streams | Its own 420 hours | Its own 210 hours | Bill |
| Over the budget | The site is paused | Bots are paused | Bots are paused | |
| Changes to the runtime | Runs in slices, clock saved at each hand-over, a lease, long tools rebuilt | None | Stop before 45 minutes | None |
| A new way in | A signed public address | None | None | None |
| New secret | Signing key | Vercel token | Perhaps none | None |
| Start | The API is often awake already | **Not known** | Not known | None |

**Why not A**, which looked like the winner. A run may work for 15 minutes and a tool for 11, and Hobby ends every request after 5. Each cut asks the model again and pays again. A tool that's cut is worse: it stops the run for a person, because nobody can tell whether it was done. We'd build the riskiest part of BotDesk anew, for one host's limit. And it spends the one budget that takes the whole site down.

**C is the second choice** if daemons start too slowly or Vercel doesn't want them switched so often. The parts around it (`WakingQueue`, alarms, `next_due`, quiet pages) are the same; only "ask for 1 instance" changes.

## Cheaper tricks

Hours of work are rough guesses for one builder with tests, to compare the ways.

| | Work | What it gives |
|---|---|---|
| Ask the database less often, fewer tasks each minute | 2 h | **Nothing**, unless every gap is longer than five minutes. And the worker still ends after 17.5 days. |
| Another free database without an hours limit (Supabase) | 4 h and moving the data | Half: the database lasts. The worker doesn't, and laptops still use up the API. |
| **Opening hours**: two Schedules switch the worker on in the morning and off at night, 12 hours a day | 4 h | **Lasts the month, just: 362 of 400 hours and 360 of 420.** Bots are silent at night, night routines run in the morning, and a laptop's app still uses up the API's memory. |
| Supabase and opening hours together | 8 h | The same with more room. The night stays silent. |
| Neon Launch, no other change | none | $19 a month, and the worker still ends after 17.5 days. |

**Opening hours are the cheapest thing that works.** They're worth having if this isn't built by about 15 January, when an always-on server would run dry again. We don't stop there, because "it answers at night" is what makes a bot worth having, and because the laptop problem needs step 3 in any case.

## Building it

Each step can be released alone, and nothing changes where `WORKER_SLEEPS` is off. The hours are the same rough guesses.

**0. Measure first (2 h, with the owner).** When the database is back: switch the daemon to 0 and 1 ten times by command line and note how long it takes until the worker takes a job, and the CPU time of a start. Send ten delayed messages and note how late they come. Look whether the API's container gets Vercel's short-lived token, whether two streams share an instance, and whether Neon sleeps with an idle `LISTEN` open. **We go on if the worker is there within 15 seconds usually and 30 at worst.** Up to a minute, we wake it when a person starts typing and keep it 15 minutes. Above that, C.

**1. Quiet when nobody's there (4 h).** Pools that shrink to nothing, no ping without a listener, `/health` without the database, the watcher four times a day.
`core/database.py`, `runtime/runner.py`, `runtime/memory.py`, `runtime/event_bus.py`, `jobs/postgres.py`, `api/v1/routes/health.py`, `scripts/watch-server.sh`, `watch-server.yml`, `deploy.yml`

**2. The worker sleeps (12 h).** `WakingQueue`, `worker_state`, `next_due`, falling asleep, the alarm and its receiver, the safety net, "Waking up…", the new meaning of "Bots are paused".
New: `jobs/waking.py`, `jobs/sleep.py`, `core/vercel.py` (the only file that knows the token), a migration, `apps/web/src/app/queues/wake-worker/route.ts`. Changed: `jobs/queue.py`, `jobs/tasks.py`, `jobs/background.py`, `worker.py`, `core/config.py`, `services/` (one query each), `routes/health.py`, `thread_controller.py`, `paused-notice.tsx`, `vercel.json`. New packages, both MIT: `vercel-queue`, `@vercel/queue`

**3. Quiet pages and the doorbell (14 h, with a desktop release).**
`thread_controller.py`, `desktop_controller.py`, `desktop_service.py`, `use-approvals-polling.ts`, the stream and chat-list hooks behind `data/store.ts`, `apps/desktop/src/local-agents/runner.ts` and its API client. A computer then counts as online when it said hello, hasn't said goodbye and hasn't missed a ring, instead of "seen in the last 90 seconds". If the API's container doesn't get the token that Queue topics need, all apps ask at the same quarter hours instead: 113 hours of database for one laptop or for ten, and up to 15 minutes until it hears of a message

**Until step 3 is out, close the desktop app when you don't need it.** Ten hours a day use up the API's month in 18 days, and that pauses the whole site.

**4. Later, if needed:** Gmail's push instead of asking, a doorbell for open pages.

### Tests

On a real Postgres, in CI:

- a job saved between the worker's last look and its "asleep", in both orders, a few hundred times: it always runs;
- 20 requests at once wake once; a rollback wakes nobody; a failed call to Vercel leaves the worker awake, or tries again;
- `next_due` of each task against its own "what's due" query: just before the time nothing is due, just after it something is;
- a server that nobody asks sends no query and opens no connection for ten minutes, with an idle `LISTEN` open (`pg_stat_database`, the way Neon counts);
- Stop, an approval and a local turn while the worker is asleep; with `WORKER_SLEEPS` off, everything as before.

On Vercel, after the release: the measurements of step 0 again; a routine at night; a deployment while it sleeps; one whole day without anybody, compared with the first line of the table; the three budgets after a week.

### Switching it on

On the live server, by its owner, when its database answers again:

1. Neon → the project → Computes → Edit: fix the size at 0.25 CU, minimum and maximum.
2. Release `main` with `WORKER_SLEEPS` unset. Nothing changes yet, except that the server is quiet when nobody's there.
3. Do step 0. Go on only if the worker is there within 15 seconds usually and 30 at worst.
4. Vercel → make a token for this one project, with an end date. Put it into the project's settings as `VERCEL_WORKER_TOKEN` (sensitive, Production), and `VERCEL_TEAM_ID` if the project belongs to a team. Never in a chat or a file.
5. Vercel → the project → Firewall → Add New → Rule: *If* Request Path *starts with* `/api/v1/health`, *then* Rate Limit, 60 requests in 60 seconds for each IP address, answer 429. The free plan has one such rule.
6. Vercel → the project → Settings → Environment Variables: **"Enable access to System Environment Variables" must be ticked.** From those BotDesk knows its project, its deployment and its region; without them the worker stays on.
7. Set `WORKER_SLEEPS=true` there too, and deploy.
8. The deploy fails when the worker couldn't be switched on: check the token, or press **Clear scaling overrides** (below). Open `/api/v1/health/worker`. For the first minute or two it says `staysOn` and why: the new version is rehearsing its alarm. When that's still there after ten minutes, the reason is in it or in the logs of the web app, the API or the worker, and the worker stays on until it's solved.
9. Look: write to a bot. Then leave every page and desktop app closed for ten minutes: Vercel shows 0 instances and `/api/v1/health/worker` still answers `ok`. Write again: "Waking up…", then the answer.

### Going back

1. Dashboard → Daemons → worker → Scale → **Clear scaling overrides** (or `vercel daemons scale worker --reset`). The worker is on again within its start time, with nothing deployed, because `vercel.json` keeps saying 1.
2. Set `WORKER_SLEEPS=false` and deploy, or it goes back to sleep.

The table `worker_state` can stay. Alarms still on their way find the worker awake. Pages and desktop apps follow what the server tells them.

## What was decided on top

1. **Steps 1 and 2 are built before step 0 is measured,** because the database is out of its hours until its next period and the parts are the same whatever the measurement says. Nothing of step 2 is on until `WORKER_SLEEPS=true`, and that is set only after step 0 on the live server.
2. **A server whose database doesn't answer says so within 5 seconds.** Today each request hangs for 30 and holds the API's memory, the strictest of the three budgets, all that time. After two failures in a row, requests are refused at once with 503 `database_unavailable` and a plain sentence; one of them asks the database again every 10 seconds. A request that changes something may have been saved before the database went away, so its sentence is "BotDesk's database stopped answering. Check whether this was saved before you try again." Signing in and other requests that keep nothing (`api/keeps_nothing.py`), and everything that only reads, say "BotDesk's database isn't answering. Try again in a moment." The page says "BotDesk's database isn't answering. What you saved before is safe." instead of an error.
3. **Mail is checked every hour while the server sleeps.** It's a setting, `MAIL_CHECK_MINUTES_ASLEEP=60`.
4. **Step 3 begins with the pages,** which need no beta feature. They're quiet only where the server says that its worker sleeps; on every other server a page asks exactly what it always asked. The desktop app's doorbell comes after step 0, with whichever of its two ways was measured to work.

## Corrected while building

2026-12-26, against the sections above.

1. **Two files know the token, not one.** The API's `core/vercel.py`, and `apps/web/src/lib/wake-worker.ts` in the web app: the function that hears an alarm has to switch the worker on itself, because nothing else is awake then.
2. **No package for the queue in Python.** An alarm is one request to Vercel's queue, so `core/vercel.py` sends it with `httpx`, which was there. The web app has `@vercel/queue` (MIT), which checks that a call comes from Vercel's queue.
3. **An alarm is set at most a day ahead.** The worker is woken four times a day anyway and then sets the next one.
4. **A row that a timed task goes by wakes the worker too.** It set its alarm before somebody made a routine for ten minutes from now. A task names those columns beside its query (`watches=`), and a saved change of one of them wakes the worker like a job does. A few harmless changes do as well, such as a new account.
5. **The daily tasks catch up.** Their hour usually passes while the worker sleeps, so a worker that starts runs what it missed in the last 25 hours, once.
6. **The worker never sleeps until both ways of waking it have worked.** Otherwise one wrong setting could switch off a worker that nobody can switch on again. *An API:* it asked Vercel for a worker and Vercel said yes (`worker_state.waker_seen_at`); if the worker is there anyway, it asks once for this. *The alarm, for each new version:* the worker sends a rehearsal, an alarm with a secret mark that rings at once. The web app hears it, switches the worker on with its own token, and hands the mark back to the API (`POST /health/worker/alarm`, over a service binding in `vercel.json`), which writes the version down (`rehearsed_by`). Vercel delivers it again every minute, and the worker sends another every ten. Until then the worker stays on and says why in its log and in `/health/worker` (`staysOn`). With `WORKER_SLEEPS` on and the token or an address missing, both write an error to their logs and the worker stays on. A version deployed while the worker sleeps gets its rehearsal from the check after the deploy: `/health/worker` has the worker switched on for it.
7. **A worker that Vercel didn't end goes back to work** after a minute and asks for 1 instance again. Jobs it's handed while it falls asleep aren't begun: they wait, and go back in the queue when the process ends. A worker that a deployment ends while it asks for 0 asks for 1 again before it goes, because the 0 would hold for the next version too.
8. **A request that saved work is answered after the worker was asked to wake,** not before: a container may stand still once its answers are out. When Vercel doesn't answer, that takes 20 seconds at most and the work is saved all the same. The wake has two connections of its own: the requests that wait for it may hold all the others.
9. **The breaker asks the database again after 1 second, then more and more slowly, up to every 10** (decision 2 above said every 10). One connection that can't be made is no outage while others work: it takes two in a row, the second begun after the first was over, and any answer in between, also on a connection that's open already, starts the count again. And a job that's running is never refused: only questions from outside are.
10. **Pages are quiet two minutes after the last work or the last touch,** whichever is later, and **only on a server whose worker sleeps.** A bot at work keeps the page listening, and so does a message that still waits its turn, but one that hasn't been heard of for 20 minutes doesn't. The desktop app's window still asks for approvals while it's hidden, because that's how a person hears of them; on a server that sleeps it doesn't.
11. **`vercel.json` says `experimentalTriggers`,** as Vercel's pages do. Its published schema already calls that the old name of `triggers`, and takes both.
12. **A local turn has two moments nobody had named.** One that was interrupted has a backup model after a few minutes and its end after a day: both are alarms now. And one that waits for a tool of BotDesk, whose maker died in the middle, goes on 15 minutes later. The tests of the alarms now run the tasks themselves (`test_next_due_postgres.py`): a worker that comes only when the alarm rings must do the same as one that looks all the time.
13. **Lessons ([ADR 0062](0062-lessons-from-corrections.md)) need no alarm.** Nothing in them happens at a time. Their one job is queued after a run's end or an undo, and wakes the worker like any other.

Known and accepted: while a computer works on a local turn, the worker stays awake. If the worker's process is killed in the moment between "0 instances" and "asleep", a job waits until the next message, an open page, an alarm, or the next time somebody asks `/health/worker`.

## What we need from the owner

1. **Neon:** fix the size at 0.25 CU (minimum and maximum), and tell us the day the hours start again (Billing).
2. **Vercel:** a token for this one project, with an end date, as `VERCEL_WORKER_TOKEN` in its settings. Never in a chat or a file.
3. **A yes to step 0** on the live server. It switches the worker off and on for about half an hour.
4. **Vercel, now, whatever we decide:** switch off "Model Training" in the team's settings. On the free plan Vercel may otherwise use what's on its servers, our users' data included.
5. **A question to Vercel's support:** is a free, open-source server for a few teams "non-commercial", and may a daemon go on and off up to 50 times a day?
6. **A decision:** mail every hour while asleep, or every 30 minutes? For one person that's 204 instead of 126 hours of database.

## What can go wrong

- **The start is slow.** Nobody documents it. A person who writes first waits for the API's container, the database, the daemon and our own start, one after the other. That's why step 0 comes first.
- **Daemons, Queues, Schedules and containers are all in beta.** Limits and prices can change. Going back takes one click, and self-hosting needs none of them.
- **The token ends or is taken away while the worker sleeps.** Nothing wakes, and "Bots are paused" says so. A new token and one press on Scale repair it.
- **Free is not a promise.** Vercel may switch off a free project without notice. The way out is the same as before: `deploy/docker-compose.yml` on any small machine.
