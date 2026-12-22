"""The marketplace's templates, kept in `catalogue.json` beside this file so they're reviewed and
versioned like code, and so the web's demo can check it shows the same ones
(`apps/web/src/data/mock/templates.test.ts`). Add one by appending an entry; ids are stable (the
web and hires key on them).

Keep it short: a template is here because it does a real job today, end to end. Taking one out
never touches the bots already hired from it, which have their own copy of everything.

`plugins` names the plugins a template works in by id ("gmail"); hiring switches the ones this
server loaded on in the bot's Tools. `firstMessage` is a good first thing to ask, which works the
moment the bot is hired. `needsLocalAgent` marks one that works through a coding tool on the
member's own computer (ADR 0033). `securityLevel` is how careful the job needs the bot to be;
hiring uses it or the organization's default, whichever is stricter.
"""

from pathlib import Path

from pydantic import TypeAdapter

from src.schemas.template import TemplateOut

CATALOGUE = Path(__file__).with_name("catalogue.json")

TEMPLATES: tuple[TemplateOut, ...] = tuple(TypeAdapter(list[TemplateOut]).validate_json(CATALOGUE.read_bytes()))
