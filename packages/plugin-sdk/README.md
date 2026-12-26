# botdesk-plugin-sdk

The contract between [BotDesk](https://github.com/alihassan-coder/botdesk) and its plugins. A plugin adds **tools** that bots can use: look something up, draft an email, create a ticket. You write the tools; BotDesk decides when a person has to approve a call.

The SDK is small on purpose. It depends only on Pydantic. It has no database, no web framework and no LLM library, and a plugin never imports the BotDesk app.

| What | Where |
|---|---|
| `PluginManifest` | who the plugin is and which tools it adds |
| `ToolSpec` | one tool: name, title, description, args model, risk class, handler, flags |
| `RiskClass` / `RISK_CLASSES` | the 7 risk classes, least to most dangerous |
| `Egress` | `fixed` (always the same service) or `open` (any address) |
| `ToolContext` | what a handler gets besides its arguments |
| `ToolResult` | what a handler returns: a JSON-friendly dict |
| `NoArgs` | the args model for a tool without arguments |
| `validate_manifest`, `PluginError` | the checks BotDesk runs before loading a plugin |
| `botdesk_plugin_sdk.testing` | `call_tool` and `make_context`, to test tools without the app |
| `ENTRY_POINT_GROUP` | `"botdesk.plugins"`, where BotDesk looks for plugins |
| `manifest_json` | the manifest as stable, sorted JSON: the checked-in `manifest.json` |
| `python -m botdesk_plugin_sdk` | `manifest` (write or `--check` `manifest.json`) and `check-imports` (the import rule) |

## Write your first plugin in 5 minutes

We'll build `weather`, a plugin with one tool. Inside the BotDesk repo, plugins live in `plugins/<name>/`; copying [`plugins/_template`](../../plugins/_template) is the quickest start (the [author guide](../../docs/plugins/README.md) walks through it). In your own repo the layout is the same.

**1. The package.** `plugins/weather/pyproject.toml`:

```toml
[project]
name = "botdesk-plugin-weather"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = ["botdesk-plugin-sdk", "httpx", "pydantic>=2.11"]

# BotDesk finds plugins here. The name is the plugin id; the value returns the manifest.
[project.entry-points."botdesk.plugins"]
weather = "botdesk_weather:weather_plugin"

[tool.uv.sources]
botdesk-plugin-sdk = { workspace = true }   # only inside the BotDesk repo

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/botdesk_weather"]
```

**2. The tool.** `plugins/weather/src/botdesk_weather/__init__.py`:

```python
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolResult, ToolSpec


class ForecastArgs(BaseModel):
    """The arguments. The model sees this JSON schema, so describe every field."""

    city: str = Field(min_length=1, max_length=80, description="City name, e.g. 'Lahore'")


async def forecast(args: ForecastArgs, ctx: ToolContext) -> ToolResult:
    ctx.logger.info("forecast for %s", args.city)
    async with httpx.AsyncClient(timeout=10) as client:
        reply = await client.get(f"https://wttr.in/{quote(args.city)}", params={"format": "j1"})
        reply.raise_for_status()
    today = reply.json()["weather"][0]
    return {"city": args.city, "maxC": today["maxtempC"], "minC": today["mintempC"]}


def weather_plugin() -> PluginManifest:
    return PluginManifest(
        id="weather",
        name="Weather",
        version="0.1.0",
        description="Today's forecast for a city.",
        tools=(
            ToolSpec(
                name="forecast",
                title="Check the weather",
                description="Get today's highest and lowest temperature for a city.",
                args_model=ForecastArgs,
                risk="read",
                handler=forecast,
                idempotent=True,  # safe to run again after a crash
                untrusted_output=False,  # True if it returns outside text (emails, web pages)
            ),
        ),
    )
```

**3. A test.** `plugins/weather/tests/test_weather.py`:

```python
from botdesk_plugin_sdk import validate_manifest
from botdesk_weather import weather_plugin


def test_the_manifest_is_valid() -> None:
    validate_manifest(weather_plugin())
```

`botdesk_plugin_sdk.testing.call_tool(weather_plugin(), "forecast", {"city": "Lahore"})` runs a tool the way BotDesk would (validates the arguments, then calls the handler with a test context). Use it with a fake HTTP client for real tests.

**4. Run it.** From the repo root: `uv sync --all-packages`, then `uv run --package botdesk-plugin-weather pytest plugins/weather`.

**5. Generate the manifest.** `uv run python -m botdesk_plugin_sdk manifest plugins/weather` writes `plugins/weather/manifest.json` from the code (keys and tools sorted, so it diffs cleanly). Commit it: BotDesk's CI runs `manifest --check` and fails when the file is stale. `python -m botdesk_plugin_sdk check-imports plugins/weather` checks the import rule: only the standard library, the package itself and the dependencies in `pyproject.toml` (here `httpx` and `pydantic` are listed because the code imports them; nothing may import the BotDesk app).

**6. Turn it on.** Add the plugin to the API's dependencies (`apps/api/pyproject.toml`, plus a `[tool.uv.sources]` line), add its id to the `PLUGINS` setting (`PLUGINS=demo,weather` in `apps/api/.env`) and start the API. Being installed is not enough: only plugins named in `PLUGINS` load. Ask a bot "what's the weather in Lahore?".

## Choosing a risk class

Pick what the tool *does*, not how likely it is to go wrong. BotDesk's policy table decides when to ask.

| Risk class | Use it for |
|---|---|
| `read` | looking something up, changing nothing |
| `write-internal` | changing something inside BotDesk (a note, a task) |
| `write-external` | a reversible change in another app (a draft, a label) |
| `external-send` | anything that leaves: an email, a message, a post |
| `spend` | anything that costs money |
| `destructive` | deleting or overwriting, can't be undone |
| `credential` | passwords, tokens or keys |

Also set:

- `egress="open"` when the tool can reach any address (a "fetch this URL" tool). In a run that has read outside text it then counts as `external-send`.
- `untrusted_output=True` when it returns text written by someone outside (an email body, a web page). Reading it "taints" the run, and risky tools ask from then on.
- `gives_addresses=True` only when its results are pages of the open web (a web search, a page read from an address). A bot that has read outside text may then open the web addresses in them without asking; every other address asks. Leave it off for anything that reads an account, messages or files: a link there can confirm, approve or sign in just by being opened.
- `idempotent=True` only when running it twice does no harm. Other tools stop and ask a person after a crash instead of running again. For services that accept an idempotency key, pass on `ctx.idempotency_key`; it stays the same across retries of one call.
- `earnable=True` lets a bot ask to use the tool by itself once people approved it enough times in a row without a change. Only for a `write-external` action that is narrow, visible and easy to put right (a label, a draft), and that can't hide, lose or send anything even when a hostile email asks for it: a few harmless calls must say something about the next one. Off, people can still choose Always allow.
- `approve_in_chat=True` puts an Approve button on the card a member gets in a messaging app like Slack, where they see the card and nothing around it. Only when the arguments are all there is to know, and it's small: sending an email or a message, making or changing a calendar event. Never for `spend`, `destructive` or `credential` (BotDesk refuses the plugin), nor when an argument only names something (a file, a thread's id, a button on a page). BotDesk goes by it for the plugins it ships itself; everything else is approved in BotDesk.
- When a tool that isn't idempotent fails, BotDesk must know whether it may still have done its thing (an email out before the answer was lost), because the model would otherwise try again. With `egress`, BotDesk sees every `ctx.http` request and works it out itself: a request that can change something (not GET, HEAD or OPTIONS) counts unless it got a 4xx answer or never connected. So reach other apps only through `ctx.http`. Without `egress`, raise `NotDone("…")` when you stopped before changing anything; any other exception stops the run for a person to check.
- When it fails, say whether another try can help: `raise NotDone("Acme is over its limit.", retry=Retry.later(60))`, `Retry.never()` (refused until a person changes something: say what), `Retry.other_arguments("team_id")` or `Retry.after_checking()`. For an answer of the other app, `retry=response.retry` reads it off the status and `Retry-After`; `ctx.http`'s own errors already have one. BotDesk adds the sentence for the model, and never offers a retry of a call that may already have happened. A failure that isn't certain to have changed nothing is a `ToolError`, not a `NotDone`.
- `summarize=lambda args: f"Send an email to {args.to}"` for a clearer approval card, and `done=lambda args: f"Email sent to {args.to}"` for the record people read afterwards.
- `confirm=…` when what the tool did can be read back cheaply (one or two requests). See below.
- `undo=…` when what the tool did can be put back without losing anything. See below.
- Text that goes out as written (a subject, a message): refuse characters that don't show on the card or reorder the text around it with `hidden_characters(text, layout=True)` (indexes; `describe_character` names one for the error). BotDesk also writes any that reach a card as `[U+202E]` (`show_hidden`).

## Confirming what a tool did

People see a receipt under a bot's reply: what it did, and whether BotDesk could confirm it. A tool confirms itself by reading back what it changed:

```python
from botdesk_plugin_sdk import Confirmation


async def confirm_sent(args: SendArgs, result: ToolResult, ctx: ToolContext) -> Confirmation:
    response = await ctx.http.request("GET", f"https://api.example.com/v1/messages/{result['id']}")
    if response.status_code == 404:
        return Confirmation(False, "Example has no such message.")
    if not response.ok:
        raise RuntimeError("Example didn't answer.")  # couldn't look: "Couldn't check", not "Not confirmed"
    return Confirmation(True, "BotDesk found it in Example's sent messages.", link=response.json()["url"])
```

- BotDesk calls it right after a call that worked, with a limit of a few seconds. It never changes how the call ended, and never makes it run again.
- It only reads: during a confirmation `ctx.http` refuses anything but GET, HEAD and OPTIONS.
- `detail` is one plain sentence in your own words. Never put text from the other app in it.
- Return `confirmed=False` only when you looked and it isn't there. Raise when you couldn't look.
- A tool without `confirm` is fine: its row says that this app has no way to check it.

`botdesk_plugin_sdk.testing.confirm_call(my_plugin(), "send", args, result, ctx)` runs it in a test.

## Undoing what a tool did

A person can undo what a bot did, from its receipt, when the tool says how. The handler returns what it really changed, and `undo` puts back exactly that:

```python
from botdesk_plugin_sdk import UndoResult


async def add_tag(args: TagArgs, ctx: ToolContext) -> ToolResult:
    before = (await ctx.http.request("GET", f"{API}/contacts/{args.contact_id}")).json()["tags"]
    await ctx.http.request("PUT", f"{API}/contacts/{args.contact_id}/tags/{args.tag}")
    return {"contactId": args.contact_id, "tag": args.tag, "added": args.tag not in before}


async def undo_add_tag(args: TagArgs, result: ToolResult, ctx: ToolContext) -> UndoResult:
    if not result.get("added"):
        return UndoResult(False, "The contact had this tag before, so there's nothing to put back.")
    response = await ctx.http.request("DELETE", f"{API}/contacts/{args.contact_id}/tags/{args.tag}")
    if response.status_code == 404:
        return UndoResult(False, "The contact is gone, so there's nothing to put back.")
    if not response.ok:
        raise RuntimeError("Example didn't answer.")  # not undone, and people may try again
    return UndoResult(True, "The contact doesn't have the tag any more.")
```

Several calls can change the same thing: a label, and then the whole thread to the bin. Undone in the wrong order, the second undo puts back what the first was meant to take away. `changed` tells BotDesk which places a call really changed, from its result, each named from the whole to the part:

```python
def changed_tag(result: ToolResult) -> list[tuple[str, ...]]:
    return [(result["contactId"], result["tag"])] if result["added"] else []


ToolSpec(name="add_tag", ..., undo=undo_add_tag, changed=changed_tag)
```

- A call waits while a later one of the same run at the same place, or around or inside it (`(contact,)` is around `(contact, tag)`), can still be undone: "The bot changed this again after that. Undo that first."
- No places: the call changed nothing, so people see no Undo. That goes for a result that doesn't say, too.
- Leave `changed` out when each call makes something of its own, which no other tool changes.

What an undo must keep to:

- An undo puts back **what was there before**, not the opposite of the call: removing a tag the contact already had would be a second mistake.
- It never overwrites a person. When the thing isn't as the call left it, change nothing and return `undone=False` with the reason ("This draft was edited since, so it stays."). It isn't offered again then.
- It never destroys for good: move a draft to the bin, don't delete it.
- It must be safe to run twice. After a crash in the middle someone presses Undo again: what is already back is `undone=True`, not an error.
- Raise when you couldn't reach the app: people see that it wasn't undone and may try again.
- `ctx` is the call's own (the same connection), and `ctx.http` may write. Only a person starts an undo, never a bot, and it gets a few seconds.
- `detail` is one plain sentence in your own words. Never put text from the other app in it.
- No `undo` for what can't be taken back (an email that left, a payment): people then see no button.

`botdesk_plugin_sdk.testing.undo_call(my_plugin(), "add_tag", args, result, ctx)` runs it in a test.

## Calling another app: auth, egress and `ctx.http` (manifest version 2)

A plugin that works on someone's account never handles a token. It declares how the account is authorised and which hosts it calls, and makes requests through `ctx.http`; BotDesk adds the credential to each request.

```python
from botdesk_plugin_sdk import ApiKeyAuth, NoArgs, PluginManifest, ToolContext, ToolResult, ToolSpec


async def whoami(_args: NoArgs, ctx: ToolContext) -> ToolResult:
    response = await ctx.http.request("GET", "https://api.example.com/v1/me")
    return {"name": response.json()["name"], "account": ctx.connection.account_label if ctx.connection else None}


PluginManifest(
    id="acme",
    name="Acme",
    version="0.1.0",
    description="Acme's API.",
    tools=(
        ToolSpec(name="whoami", title="Who am I", description="...", args_model=NoArgs, risk="read", handler=whoami),
    ),
    auth=ApiKeyAuth(header="X-Api-Key"),  # people paste a key in Connect apps
    egress=("api.example.com",),  # the only hosts ctx.http may call
)
```

All optional, so a version-1 plugin loads unchanged:

| Field | What it is |
|---|---|
| `auth` | `ApiKeyAuth(header, prefix)`, or `OAuth2Auth(provider, authorize_url, token_url, scope_sets={"read": (...), "full": (...)}, revoke_url, extra_authorize_params, account, implied_scopes)` for "Sign in with ...". `implied_scopes={broad: (narrow, ...)}` says a broader scope already gives narrower ones (Google's `gmail.modify` includes `gmail.readonly`). None: the plugin needs no account. |
| `egress` | exact host names, lowercase, no scheme or port. Required with `auth`, and enforced: any other host is refused. |
| `ToolSpec.scopes` | the OAuth scopes a tool needs (from `scope_sets`); a connection granted fewer (counting `implied_scopes`) isn't offered the tool. |
| `settings_model`, `bot_settings_model` | Pydantic models for the organization's and each bot's settings; their JSON Schema drives the forms. The bot's validated settings arrive as `ctx.settings`. |
| `triggers` | `TriggerSpec(name, title, description, poll, interval_seconds=300, untrusted_payload=True)`: things in the other app that start a run. Declared now; BotDesk runs them later (roadmap 6.3). |

`ctx.http.request(method, url, *, params, json, data, headers) -> HttpResponse` (`status_code`, `headers`, `content`, `.text`, `.json()`, `.ok`). It allows only `https` to your `egress` hosts, never follows redirects, refuses private network addresses, caps the response at 10 MB and times out with the tool. Refusals raise `HttpError` subclasses (`HostNotAllowed`, `NoAnswer`, `ResponseTooLarge`, `NotConnected` when no account is connected; `HostNotAllowed` and `NotConnected` are also `NotDone`: nothing was sent); let them propagate and the bot sees the message. `ctx.connection` (`ConnectionInfo`: id, connector, account label, owner kind, granted scopes) says which account the call works on; it never holds a secret.

Test without a network or a token:

```python
from botdesk_plugin_sdk.testing import FakeHttp, call_tool, make_context

http = FakeHttp(acme_plugin())  # only the manifest's egress hosts; others raise HostNotAllowed
http.route("GET", "https://api.example.com/v1/me", json={"name": "Acme Inc"})
result = await call_tool(acme_plugin(), "whoami", {}, make_context(http=http))
assert http.requests[0].url == "https://api.example.com/v1/me"
```

## The rules BotDesk checks at load time

A plugin that breaks one is skipped with a log line saying why; it never stops the API.

- The plugin id is lowercase letters, digits and dashes, starting with a letter, and matches the entry-point name.
- Tool names are lowercase letters, digits and underscores, unique in the plugin.
- Every tool has a title, a description, a known risk class and egress.
- `args_model` is a Pydantic `BaseModel` class.
- The handler is an `async def`. A blocking handler would stall every other bot on the server.
- Version 2: `auth` is `ApiKeyAuth` or `OAuth2Auth` (OAuth URLs are https); a plugin with `auth` lists its `egress` hosts; tool `scopes` come from the auth's scope sets; trigger names are unique, `poll` is async and runs at most once a minute. A plugin with `auth` or triggers may have no tools yet.

Run the same checks in your tests with `validate_manifest(your_plugin())`.

## What a handler may and may not do

`ToolContext` carries the organization, bot and run ids, the tool call id, the idempotency key, a logger, and (version 2) `http`, `connection` and `settings`. It has no database session and no token: a plugin gets only what BotDesk hands it. Return a small JSON-friendly dict, never secrets. Raise an exception when something fails; BotDesk records the error and the bot sees a short message.

## Versions and releases

The SDK follows semantic versioning on its own clock (`sdk-v0.1.0`), separate from the BotDesk app ([ADR 0006](../../docs/adr/0006-repo-structure-plugins-and-project.md)). `PluginManifest.to_json()` carries a `manifestVersion` (now 2: it adds `auth`, `egress`, per-tool `scopes`, `triggers`, `settingsSchema` and `botSettingsSchema`), so the app can tell which manifest shape it is reading.

### Releases

Automated with [release-please](https://github.com/googleapis/release-please) for this package only (`release-please-config.json` and `.release-please-manifest.json` at the repo root, `.github/workflows/release.yml`):

1. Every push to `main` updates a release pull request for `packages/plugin-sdk`, built from the Conventional Commits that touched this folder, whatever their scope (a `feat` bumps the minor version while we're below 1.0, a `fix` the patch). It bumps `version` in `pyproject.toml` and `__version__` in `__init__.py` and writes `CHANGELOG.md`.
2. Merging that pull request tags `sdk-vX.Y.Z` and creates the GitHub Release.
3. The `publish-sdk` job in the same workflow tests the SDK at that tag, runs `uv build --package botdesk-plugin-sdk` and `uv publish` with **Trusted Publishing** (no PyPI token is stored anywhere).

Publishing never runs for pull requests (the workflow only runs on pushes to `main`) or forks (it checks `github.repository == 'alihassan-coder/botdesk'`; change that line and the PyPI publisher if the repo moves). The manifest starts at `0.0.0` (nothing released yet), so the first release pull request proposes `0.1.0`.

**One-time setup (owner):**

1. **PyPI:** sign in at pypi.org → *Your account* → *Publishing* → *Add a new pending publisher* → GitHub, with:
   - PyPI project name: `botdesk-plugin-sdk`
   - Owner: `alihassan-coder`
   - Repository name: `botdesk`
   - Workflow name: `release.yml`
   - Environment name: `pypi`

   A pending publisher reserves the name and turns into a normal trusted publisher on the first upload. (If the project already exists on PyPI, add the same publisher under the project's *Settings* → *Publishing* instead.)
2. **GitHub environment:** repo *Settings* → *Environments* → *New environment* → `pypi`. Optional but recommended: add yourself under *Required reviewers*, so every upload waits for a click, and limit *Deployment branches and tags* to `main` (the publish job runs from the push to `main` that merged the release pull request).
3. **Let release-please open pull requests:** repo *Settings* → *Actions* → *General* → *Workflow permissions* → tick *Allow GitHub Actions to create and approve pull requests*.
4. **Turn releases on:** repo *Settings* → *Secrets and variables* → *Actions* → *Variables* → add `SDK_RELEASES` = `on`. Until then the release workflow is skipped on every push.

If a publish fails after the tag exists, fix the cause and use *Re-run jobs* on that workflow run: it checks out the same tag.

## Licence

MIT.
