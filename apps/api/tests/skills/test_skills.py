"""Skills (ADR 0025): the organization's library, which bots have each skill, and skills.sh
(search, preview, import exactly what was previewed)."""

from typing import Any

import httpx

from src.services.skill_service import parse_skill_md
from tests.conftest import FakeProviders, sign_up

SKILL_MD = """---
name: launch-posts
description: >
  Writes LinkedIn launch posts in our voice.
  Use when asked for a launch or release post.
license: MIT
---

# Launch posts

1. Open with the outcome, not the feature.
2. See references/voice.md for our voice.
"""

DOWNLOAD = {
    "files": [
        {"path": "SKILL.md", "contents": SKILL_MD},
        {"path": "references/voice.md", "contents": "Short sentences. No hype."},
        {"path": "../outside.md", "contents": "kept out"},
    ],
    "hash": "abc123",
}


def skills_sh(download: dict[str, Any] | None = None, *, search: dict[str, Any] | None = None) -> Any:
    """skills.sh's API: its search, and the download of one skill (`vercel-labs/skills/launch-posts`)."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/search":
            return httpx.Response(200, json=search or {"skills": []})
        if request.url.path == "/api/download/vercel-labs/skills/launch-posts":
            return httpx.Response(200, json=download or DOWNLOAD)
        return httpx.Response(404, json={"error": "not found"})

    return answer


async def _org(client: httpx.AsyncClient) -> str:
    me = await sign_up(client)
    return f"/api/v1/orgs/{me['organizations'][0]['id']}"


async def _write(client: httpx.AsyncClient, org: str, name: str = "weekly-report", **changes: Any) -> dict[str, Any]:
    body = {
        "name": name,
        "description": "How we write the weekly report.",
        "instructions": "Three bullets, then numbers.",
    }
    created = await client.post(f"{org}/skills", json={**body, **changes})
    assert created.status_code == 201, created.text
    skill: dict[str, Any] = created.json()
    return skill


async def _member(client: httpx.AsyncClient, org: str) -> None:
    """Signs a member in, in place of the owner."""
    invite = await client.post(f"{org}/invitations", json={"email": "sara@acme.dev", "role": "member"})
    token = invite.json()["inviteUrl"].rsplit("/", 1)[1]
    client.cookies.clear()
    await sign_up(client, name="Sara", email="sara@acme.dev")
    assert (await client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200


# Writing skills


async def test_an_admin_writes_a_skill_kept_as_skill_md(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    skill = await _write(client, org)
    assert (skill["name"], skill["source"], skill["botIds"]) == ("weekly-report", "custom", [])
    assert skill["instructions"] == "Three bullets, then numbers."
    assert [f["path"] for f in skill["files"]] == ["SKILL.md"]

    listed = (await client.get(f"{org}/skills")).json()
    assert [s["name"] for s in listed] == ["weekly-report"]
    assert "instructions" not in listed[0]

    changed = await client.patch(f"{org}/skills/{skill['id']}", json={"instructions": "Two bullets."})
    assert changed.json()["instructions"] == "Two bullets."
    assert changed.json()["description"] == "How we write the weekly report."


async def test_a_skill_name_is_lowercase_words_and_unique(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    for bad in ("Weekly Report", "weekly_report", "-weekly", "weekly--report"):
        refused = await client.post(f"{org}/skills", json={"name": bad, "description": "d", "instructions": "i"})
        assert refused.status_code == 400, bad
    await _write(client, org)
    taken = await client.post(f"{org}/skills", json={"name": "weekly-report", "description": "d", "instructions": "i"})
    assert taken.status_code == 409


# Giving skills to bots


async def test_any_bot_can_be_given_any_skill(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    writer = (await client.post(f"{org}/bots", json={"name": "Writer"})).json()
    coder = (await client.post(f"{org}/bots", json={"name": "Coder"})).json()
    report = await _write(client, org)
    style = await _write(client, org, "code-style")

    on = await client.put(f"{org}/bots/{writer['id']}/skills", json={"skillIds": [report["id"], style["id"]]})
    assert on.status_code == 200, on.text
    assert sorted(on.json()) == sorted([report["id"], style["id"]])
    shared = await client.patch(f"{org}/skills/{report['id']}", json={"botIds": [writer["id"], coder["id"]]})
    assert sorted(shared.json()["botIds"]) == sorted([writer["id"], coder["id"]])
    assert (await client.get(f"{org}/bots/{coder['id']}/skills")).json() == [report["id"]]

    assert (await client.delete(f"{org}/skills/{report['id']}")).status_code == 204
    assert (await client.get(f"{org}/bots/{writer['id']}/skills")).json() == [style["id"]]
    assert (await client.get(f"{org}/bots/{coder['id']}/skills")).json() == []


async def test_skills_and_bots_stay_in_their_organization(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    skill = await _write(client, org)
    client.cookies.clear()
    other = await sign_up(client, name="Bea", email="bea@other.dev")
    other_org = f"/api/v1/orgs/{other['organizations'][0]['id']}"
    bot = (await client.post(f"{other_org}/bots", json={"name": "Scout"})).json()

    refused = await client.put(f"{other_org}/bots/{bot['id']}/skills", json={"skillIds": [skill["id"]]})
    assert refused.status_code == 404
    assert (await client.get(f"{other_org}/skills/{skill['id']}")).status_code == 404
    assert (await client.get(f"{org}/skills")).status_code in (403, 404)


async def test_members_give_skills_to_bots_but_dont_change_the_library(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    org = await _org(client)
    bot = (await client.post(f"{org}/bots", json={"name": "Writer"})).json()
    skill = await _write(client, org)
    await _member(client, org)

    assert [s["name"] for s in (await client.get(f"{org}/skills")).json()] == ["weekly-report"]
    assert (await client.get(f"{org}/skills/{skill['id']}")).json()["instructions"]
    assert (await client.put(f"{org}/bots/{bot['id']}/skills", json={"skillIds": [skill["id"]]})).status_code == 200
    assert (await client.patch(f"{org}/skills/{skill['id']}", json={"botIds": []})).status_code == 200

    body = {"name": "mine", "description": "d", "instructions": "i"}
    assert (await client.post(f"{org}/skills", json=body)).status_code == 403
    assert (await client.patch(f"{org}/skills/{skill['id']}", json={"instructions": "x"})).status_code == 403
    assert (await client.delete(f"{org}/skills/{skill['id']}")).status_code == 403
    providers.answer("skills.sh", handler=skills_sh())
    assert (await client.get(f"{org}/skills/search", params={"q": "posts"})).status_code == 403
    assert providers.calls_to("skills.sh") == 0


# skills.sh


async def test_search_lists_skills_sh_skills(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    org = await _org(client)
    found = {
        "skills": [
            {
                "id": "vercel-labs/skills/launch-posts",
                "name": "launch-posts",
                "installs": 1200,
                "source": "vercel-labs/skills",
            },
            {"id": "not a ref", "name": "broken"},
            {"id": "acme/kit/seo", "name": "seo", "source": "acme/kit"},
        ]
    }
    providers.answer("skills.sh", handler=skills_sh(search=found))
    listed = await client.get(f"{org}/skills/search", params={"q": "launch posts"})
    assert listed.status_code == 200, listed.text
    assert listed.json() == [
        {
            "ref": "vercel-labs/skills/launch-posts",
            "name": "launch-posts",
            "source": "vercel-labs/skills",
            "installs": 1200,
        },
        {"ref": "acme/kit/seo", "name": "seo", "source": "acme/kit", "installs": 0},
    ]
    sent = providers.requests[-1]
    assert sent.url.params["q"] == "launch posts"
    assert sent.headers["user-agent"] == "BotDesk"

    assert (await client.get(f"{org}/skills/search", params={"q": "  "})).json() == []


async def test_skills_sh_down_is_a_plain_error(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    down = await client.get(f"{org}/skills/search", params={"q": "posts"})
    assert down.status_code == 400
    assert "skills.sh" in down.json()["detail"]


async def test_a_previewed_skill_is_imported_with_its_files(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    org = await _org(client)
    providers.answer("skills.sh", handler=skills_sh())
    preview = await client.post(f"{org}/skills/preview", json={"ref": "vercel-labs/skills/launch-posts"})
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    assert (shown["name"], shown["hash"], shown["taken"]) == ("launch-posts", "abc123", False)
    assert (
        shown["description"]
        == "Writes LinkedIn launch posts in our voice. Use when asked for a launch or release post."
    )
    assert shown["instructions"].startswith("# Launch posts")
    assert [f["path"] for f in shown["files"]] == ["SKILL.md", "references/voice.md"]  # ../outside.md kept out

    imported = await client.post(
        f"{org}/skills/import", json={"ref": "vercel-labs/skills/launch-posts", "hash": "abc123"}
    )
    assert imported.status_code == 201, imported.text
    skill = imported.json()
    assert (skill["source"], skill["sourceRef"]) == ("skills.sh", "vercel-labs/skills/launch-posts")
    assert [f["path"] for f in skill["files"]] == ["SKILL.md", "references/voice.md"]

    again = await client.post(f"{org}/skills/preview", json={"ref": "vercel-labs/skills/launch-posts"})
    assert again.json()["taken"] is True
    twice = await client.post(f"{org}/skills/import", json={"ref": "vercel-labs/skills/launch-posts", "hash": "abc123"})
    assert twice.status_code == 409


async def test_a_skill_that_changed_since_the_preview_is_refused(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    org = await _org(client)
    providers.answer("skills.sh", handler=skills_sh({**DOWNLOAD, "hash": "changed"}))
    refused = await client.post(
        f"{org}/skills/import", json={"ref": "vercel-labs/skills/launch-posts", "hash": "abc123"}
    )
    assert refused.status_code == 409
    assert "Preview it again" in refused.json()["detail"]
    assert (await client.get(f"{org}/skills")).json() == []


async def test_only_real_skills_are_imported(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    org = await _org(client)
    ref = {"ref": "vercel-labs/skills/launch-posts"}

    providers.answer("skills.sh", handler=skills_sh({"files": [{"path": "README.md", "contents": "hi"}], "hash": "h"}))
    assert (await client.post(f"{org}/skills/preview", json=ref)).status_code == 400

    huge = {
        "files": [{"path": "SKILL.md", "contents": SKILL_MD}, {"path": "big.md", "contents": "x" * 600_000}],
        "hash": "h",
    }
    providers.answer("skills.sh", handler=skills_sh(huge))
    too_big = await client.post(f"{org}/skills/preview", json=ref)
    assert too_big.status_code == 400
    assert "512 KB" in too_big.json()["detail"]

    assert (await client.post(f"{org}/skills/preview", json={"ref": "../../etc"})).status_code == 400
    missing = await client.post(f"{org}/skills/preview", json={"ref": "acme/kit/nope"})
    assert missing.status_code == 404


# SKILL.md


def test_skill_md_frontmatter_and_instructions() -> None:
    text = parse_skill_md(SKILL_MD)
    assert text.name == "launch-posts"
    assert text.description.endswith("release post.")
    assert text.meta["license"] == "MIT"
    assert text.instructions.startswith("# Launch posts")

    plain = parse_skill_md("# Just instructions\n\nDo the thing.")
    assert (plain.name, plain.description, plain.instructions) == ("", "", "# Just instructions\n\nDo the thing.")

    broken = parse_skill_md("---\nname: [unclosed\n---\nBody")
    assert broken.name == ""
    assert broken.instructions.startswith("---")


async def test_the_preview_shows_every_file_in_full(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    """What a bot will read is what the admin reads first: reference files too, not just their names."""
    org = await _org(client)
    providers.answer("skills.sh", handler=skills_sh())
    shown = (await client.post(f"{org}/skills/preview", json={"ref": "vercel-labs/skills/launch-posts"})).json()
    assert shown["otherFiles"] == [
        {"path": "references/voice.md", "sizeBytes": 25, "contents": "Short sentences. No hype."}
    ]

    await client.post(f"{org}/skills/import", json={"ref": "vercel-labs/skills/launch-posts", "hash": "abc123"})
    skill = (await client.get(f"{org}/skills")).json()[0]
    detail = (await client.get(f"{org}/skills/{skill['id']}")).json()
    assert [f["contents"] for f in detail["otherFiles"]] == ["Short sentences. No hype."]


def test_frontmatter_with_aliases_or_too_long_is_not_read() -> None:
    """Aliases can expand a few lines into gigabytes ("billion laughs"); frontmatter never needs them."""
    bomb = "---\nname: x\na: &a [1, 1, 1, 1, 1, 1, 1, 1, 1]\nb: [*a, *a, *a, *a, *a, *a, *a, *a, *a]\n---\nBody"
    assert parse_skill_md(bomb).meta == {}
    long = "---\nname: x\ndescription: " + "y" * 10_000 + "\n---\nBody"
    assert parse_skill_md(long).name == ""


async def test_a_skills_sh_answer_too_big_is_refused(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    org = await _org(client)
    huge = {"files": [{"path": "SKILL.md", "contents": "x" * (5 * 1024 * 1024)}], "hash": "h"}
    providers.answer("skills.sh", handler=skills_sh(huge))
    refused = await client.post(f"{org}/skills/preview", json={"ref": "vercel-labs/skills/launch-posts"})
    assert refused.status_code == 400
    assert "512 KB" in refused.json()["detail"]
