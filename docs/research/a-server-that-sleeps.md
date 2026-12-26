# A server that sleeps: what Neon and Vercel really allow for free

> Researched 2026-12-26 from first-party pages only (Neon's and Vercel's documentation, Neon's source, GitHub's documentation, the vendors' own pricing pages) and from BotDesk's own code and runs. Dates in brackets are the "last updated" date of the page. Plan limits change often: check them again before building.
> Question: can the public server ([ADR 0032](../adr/0032-public-server-on-vercel.md)) cost nothing while nobody uses it, wake within seconds, and last the whole month for a few small teams, without paying? The decision that follows from this is [ADR 0061](../adr/0061-a-server-that-sleeps.md).
> "Not confirmed" marks what no page settles. It needs a measurement on the real server.

## In short

- **There are three monthly budgets, not one**, and today's server breaks all three: the database (400 hours at the smallest size), the worker (420 hours at 1 GiB) and the API's memory (180 hours). The database ran out first.
- **Nothing in the plans forbids a server that sleeps.** Neon sleeps by itself after five quiet minutes. A Vercel daemon can be set to 0 and back to 1 instance with one API call. A delayed Queue message is a precise enough alarm clock, free, up to seven days ahead.
- **An idle database connection doesn't keep Neon awake, an idle `LISTEN` neither.** Queries and new connections do. BotDesk makes those all day: every 10 seconds and every minute.
- **A Vercel function on the free plan stops after 300 seconds.** Some of BotDesk's tools run for 600. A worker made of short function calls would have to cut runs in the middle.
- **The strictest budget is the API's memory, because going over it pauses the whole site**, not just the bots. One laptop with the desktop app open for ten hours a day uses 600 of the 360 GB-hours.
- **GitHub's clock can't wake a server.** Our own half-hourly check really ran every four to eight hours.

## Neon, Free plan

| Question | Answer | Source |
|---|---|---|
| Hours | 100 CU-hours a month for each project: 400 hours at 0.25 CU. It may grow to 2 CU by itself, and then the hours go up to eight times as fast. Pin the maximum to 0.25. | [Plans](https://neon.com/docs/introduction/plans) (2026-12-23) |
| When it sleeps | After 5 minutes without activity. Free can't change that; Launch can only switch it off; Scale can choose from 1 minute. | [Scale to zero guide](https://neon.com/docs/guides/scale-to-zero-guide) (2026-12-17) |
| Does a query or an open transaction keep it awake? | Yes. A connection that is idle inside a transaction counts as active. | [Compute lifecycle](https://neon.com/docs/introduction/compute-lifecycle) (2026-09-16) |
| Does an open, idle connection? | No. Neon closes it when it sleeps. | The same page |
| Does an idle `LISTEN`? | No. Neon's page says listeners are lost when it sleeps, so they don't prevent it. The code agrees, see below. | [Compatibility](https://neon.com/docs/reference/compatibility), [monitor.rs](https://github.com/neondatabase/neon/blob/main/compute_tools/src/monitor.rs) |
| Does a new connection? | Yes, each one starts the 5 minutes again. | [Computes](https://neon.com/docs/manage/computes) (2026-12-15) |
| Waking | A few hundred milliseconds; a little longer after a week of sleep. | [Compute lifecycle](https://neon.com/docs/introduction/compute-lifecycle) |
| At the limit | The project's compute stops until the next billing period or an upgrade, and connections fail with SQLSTATE 53000. No data is lost. | [Plans](https://neon.com/docs/introduction/plans), questions at the end |
| When it resets | Each monthly billing period. That this is the 1st for a Free account is likely, but not confirmed: the console's Billing page shows the period. | [Plans](https://neon.com/docs/introduction/plans), [Billing](https://neon.com/docs/introduction/manage-billing) |
| Other limits | 1 GB of data and 5 GB sent out a month for each project. Over the 5 GB, the compute stops too. | [Plans](https://neon.com/docs/introduction/plans) |
| The next plan up | Launch: $0.106 a CU-hour, no minimum, no bill under $0.50. Always on at 0.25 CU is about $19 a month; 350 hours are about $9. | [Plans](https://neon.com/docs/introduction/plans) |

**What Neon's own watcher looks at.** Every half second it compares the databases' total active time and number of sessions with the last look, then the time each client's state last changed. Any client that isn't `idle` counts as active now. So do logical replication and a running autovacuum. An idle connection keeps its old state time, whatever it listens to, so it doesn't count. The public copy of this file last changed in July 2025, and the public repository was last updated in August 2026: what runs in Neon's cloud today may differ, so this has to be seen once on the real database.

**What keeps ours awake.** The worker asks for jobs every 10 seconds and writes a heartbeat every 10 seconds. Eight tasks run every minute. The connection pools in `runtime/runner.py`, `runtime/memory.py` and `jobs/postgres.py` hold at least one connection. (*Corrected 2026-12-26:* they don't renew it while nothing happens. psycopg_pool 3.3.3 looks at a connection's age only when it's given back, so an idle pool asks nothing.) The live-events connection asks `SELECT 1` every 60 seconds. An open chat reads the database every 5 seconds, and a desktop app every 3.

## Vercel, Hobby plan

### Functions, and so the API's container

| Question | Answer | Source |
|---|---|---|
| Longest request | 300 seconds, streams included. It can't be raised on Hobby. | [Duration](https://vercel.com/docs/functions/configuring-functions/duration), [Hobby](https://vercel.com/docs/plans/hobby) (2026-11-12) |
| Size | 2 GB and 1 vCPU, fixed. | [Limits](https://vercel.com/docs/functions/limitations) |
| A month | 4 hours of active CPU, 360 GB-hours of memory, 1,000,000 calls. The memory is 180 hours of one instance. | [Usage](https://vercel.com/docs/functions/usage-and-pricing) (2026-12-16) |
| When memory counts | From the first request until the last open one ends. An open stream or a waiting long poll counts all the time. | The same page |
| Work after the answer | `waitUntil` is there for Node.js, not for Python or containers. The instance is paused when the last request ends, so background loops stop too. | [Background workers](https://vercel.com/docs/background-workers) (2026-12-16) |
| Containers | Beta. Sleep after 5 minutes without traffic, with 30 seconds to finish. | [Container](https://vercel.com/docs/functions/runtimes/container) (2026-12-05) |
| Over the limit | The whole deployment is paused. Usually for 30 days, and **it doesn't come back by itself**. | [Usage](https://vercel.com/docs/functions/usage-and-pricing), [Fair use](https://vercel.com/docs/limits/fair-use-guidelines) (2026-12-15) |

### Daemons, and so the worker

| Question | Answer | Source |
|---|---|---|
| A month | 5 hours of active CPU and 420 GB-hours, apart from the functions' budget. At 1 GiB that is 420 hours, 17.5 days. | [Limits](https://vercel.com/docs/daemons/limits) (2026-11-08) |
| Over the limit | The daemons stop until the 1st of the next month (UTC). The site stays up. | The same page |
| Time limit | None for a daemon. After a stop signal it can get up to 3,600 seconds to finish. | The same page |
| To zero and back | Not by itself. The dashboard, the command line and the REST API set the number of instances for each region. The number stays across deployments until it's cleared. | [Managing daemons](https://vercel.com/docs/daemons/managing-daemons) (2026-11-13), [API](https://vercel.com/docs/rest-api/daemons/override-a-project-daemon-s-instance-counts) |
| A daemon that just exits | Is started again. It has to be set to 0 to stay away. | [Daemons](https://vercel.com/docs/daemons) (2026-12-15) |
| Who may do it | An access token. It can be limited to one project, and can then read and change everything in that project. | [Access tokens](https://vercel.com/docs/accounts/access-tokens) |
| How long a start takes | **Not confirmed.** The page only says that scaling happens in the background. | |
| How often it may be changed | **Not confirmed.** The table of API limits has no line for it. | [Limits](https://vercel.com/docs/limits) (2026-12-10) |

### Alarm clocks

| | How precise | How many on Hobby | Set from our code | Source |
|---|---|---|---|---|
| **Queues**, a delayed message (beta) | No spread is documented. How late it can be is not confirmed. | 1,000,000 operations a month; up to 7 days ahead | Yes, over HTTP, with the deployment's own short-lived token | [Pricing](https://vercel.com/docs/queues/pricing) (2026-09-30), [API](https://vercel.com/docs/queues/api) (2026-11-08) |
| **Schedules** (beta) | Up to 15 minutes late, always | At most every 15 minutes; 500 created at runtime and 5,000 runs a billing period | Yes, but only to start a queue topic | [Limits](https://vercel.com/docs/schedules/limits) (2026-12-16) |
| **GitHub Actions** | Can be late or skipped when GitHub is busy | At most every 5 minutes; off after 60 days without activity in the repository | No | [Schedule event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) |
| **cron-job.org** | Every minute; gives up on an answer after 30 seconds | Free | Another account, and a public address to call | [Questions](https://cron-job.org/en/faq/) |

- **What GitHub's clock did for us:** `watch-server.yml` asks for a run every 30 minutes. Between 2026-12-22, 18:14 and 2026-12-26, 02:38 UTC it ran 15 times instead of about 160, four to eight hours apart (`gh run list --workflow watch-server.yml`). So an outage is noticed after hours, not after 30 minutes.
- **Who receives a Queue message:** a function in the project that nobody else can call. The pages show functions in JavaScript and Python as receivers, also inside a service. None shows a container ([Concepts](https://vercel.com/docs/queues/concepts), 2026-11-08). Our web app can be one.
- **A topic can also be read without a receiver function:** the answer comes at once, also when it's empty, and each read is one operation. That's what a doorbell for desktop apps needs ([API](https://vercel.com/docs/queues/api)).
- **A message may arrive twice**, and no page shows a way to take one back. A wake-up must therefore do no harm when it comes for nothing. Messages with the same key are sent on only once.
- **The token:** a function gets it with each request, a daemon in a file ([OIDC](https://vercel.com/docs/oidc/reference), 2026-12-04, [Daemons](https://vercel.com/docs/daemons)). That a container service gets it the way a function does is not confirmed. That it could also change a daemon's instances is not documented; the API's page names an access token.

### Sandboxes

A Vercel Sandbox can start from our own image and has its own free budget: 5 hours of active CPU, 420 GB-hours and 5,000 starts a month. One vCPU comes with 2 GB, so that's 210 hours. A session ends after 45 minutes at most ([Pricing](https://vercel.com/docs/sandbox/pricing), 2026-12-16; [Images](https://vercel.com/docs/sandbox/concepts/images)). It's the second choice for the worker if daemons start too slowly.

### Terms

- Hobby is for personal or non-commercial use, and Vercel may switch off a free project without notice ([Terms](https://vercel.com/legal/terms), Hobby plan). A free, open-source server fits the words. Whether it still does when companies use it for their work is **not confirmed**: only Vercel can say.
- Getting around the limits breaks the fair-use rules ([Fair use](https://vercel.com/docs/limits/fair-use-guidelines)). Using less by sleeping doesn't. Spreading one server over several accounts would.
- **On Hobby, Vercel may use what we put there to train AI models, unless the team switches it off in its settings** (Terms, "Your Content"). That includes our users' data as far as it is on Vercel. Switch it off, whatever we decide here.

## Other free databases without an hours limit

| | Limit that matters | Sleeps? | Fits? |
|---|---|---|---|
| [Supabase](https://supabase.com/pricing.md) | 500 MB of data, 5 GB sent out a month, two projects | [Paused](https://supabase.com/docs/guides/platform/free-project-pausing.md) after about a week with little use, and a person has to press Resume. A few queries a day keep it going. | Yes. Vercel to Supabase over IPv4 needs their [session pooler](https://supabase.com/docs/guides/database/connecting-to-postgres.md), which allows `LISTEN`. |
| [Aiven](https://aiven.io/docs/products/postgresql/concepts/pg-free-tier.md) | 1 GB of data, 20 connections, one service | May be switched off when unused, with a notice; may change region at any time | Just. 20 connections are few: the API and the worker have several pools each. |
| [Prisma Postgres](https://www.prisma.io/docs/postgres) | 200,000 operations a month, 2 GB | No | No. Today's worker alone asks more than 500,000 times a month. |

This solves only the database's budget. The worker still stops after 17.5 days, and laptops still use up the API's memory.

## What a run needs

From our code, for the choice in the ADR:

- A run may work for 15 minutes a round, up to four rounds. A tool may take up to 660 seconds (a cloud computer) or 600 (writing a file in the workshop), a model step several minutes.
- A run that waits for an approval, for another bot or for a person's computer holds no worker and no connection. Only its row in the database waits. This is what makes sleeping possible at all.
- A run that is cut off carries on from its last checkpoint. A model step that was going on is asked again, and paid for again. A tool call that had started and has no result stops the run for a person ([ADR 0004](../adr/0004-agent-runtime-and-safety.md)): it is never done twice and never said to be undone.
- The worker is already made to be stopped: it puts its jobs back when it gets the signal (`jobs/postgres.py`).
- Every task that runs each minute first looks for what is due. So "when is the next thing due?" has an answer for each of them.

## Not confirmed

1. How long a daemon takes from 0 to 1 until our worker takes a job. **The whole plan stands on this.**
2. Whether Vercel minds a daemon that starts and stops 10 to 50 times a day, and whether there's a limit or a shortest time that counts.
3. How late a delayed Queue message arrives.
4. Whether several open streams share one instance of our container. The documentation speaks of several requests in one container, but doesn't name the number.
5. Whether a container service gets the short-lived token.
6. Whether Neon's cloud today does what its public source does, with our pooled address too.
7. How much active CPU one start of the worker costs. 5 hours a month are 15 seconds each for the 1,150 starts of the busiest case in the ADR.
8. The day a Free project's hours start again.
9. What Vercel says about a free public server used by companies.
