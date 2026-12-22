"""What each AI provider answers to a web search, in the shape its API really uses (from its docs and the
installed SDKs' types, 2026-12-22). No real answers were recorded: there's no live key in tests."""

from typing import Any

SOURCE = "https://www.example.com/pricing?plan=pro&ref=a"
OTHER = "https://blog.example.org/2026/12/prices"


def anthropic_answer() -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "stop_reason": "end_turn",
        "content": [
            {
                "type": "server_tool_use",
                "id": "srvtoolu_1",
                "name": "web_search",
                "input": {"query": "acme pricing"},
            },
            {
                "type": "web_search_tool_result",
                "tool_use_id": "srvtoolu_1",
                "content": [
                    {
                        "type": "web_search_result",
                        "url": OTHER,
                        "title": "Prices went up",
                        "encrypted_content": "EqgfCioIARgB",
                        "page_age": "December 1, 2026",
                    },
                    {
                        "type": "web_search_result",
                        "url": SOURCE,
                        "title": "Pricing",
                        "encrypted_content": "EqgfCioIARgC",
                        "page_age": None,
                    },
                ],
            },
            {
                "type": "text",
                "text": "Acme Pro costs $20 a month.",
                "citations": [
                    {
                        "type": "web_search_result_location",
                        "url": SOURCE,
                        "title": "Pricing",
                        "encrypted_index": "Eo8BCioIAhgB",
                        "cited_text": "Pro is $20 per month, billed yearly.",
                    }
                ],
            },
        ],
        "usage": {
            "input_tokens": 6000,
            "output_tokens": 200,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0},
        },
    }


def openai_answer() -> dict[str, Any]:
    text = f"Acme Pro costs $20 a month ([example.com]({SOURCE}))."
    return {
        "id": "resp_1",
        "object": "response",
        "status": "completed",
        "model": "gpt-6-luna",
        "output": [
            {"type": "reasoning", "id": "rs_1", "summary": []},
            {
                "type": "web_search_call",
                "id": "ws_1",
                "status": "completed",
                "action": {
                    "type": "search",
                    "query": "acme pricing",
                    "queries": ["acme pricing"],
                    "sources": [{"type": "url", "url": OTHER}, {"type": "url", "url": SOURCE}],
                },
            },
            {
                "type": "web_search_call",
                "id": "ws_2",
                "status": "completed",
                "action": {"type": "open_page", "url": SOURCE},
            },
            {
                "type": "message",
                "id": "msg_1",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": text,
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": SOURCE,
                                "title": "Pricing",
                                "start_index": 28,
                                "end_index": len(text) - 1,
                            }
                        ],
                    }
                ],
            },
        ],
        "usage": {
            "input_tokens": 6000,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 200,
            "output_tokens_details": {"reasoning_tokens": 64},
            "total_tokens": 6200,
        },
    }


def openrouter_answer() -> dict[str, Any]:
    return {
        "id": "gen-1",
        "object": "chat.completion",
        "model": "openai/gpt-6-luna",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": f"Acme Pro costs $20 a month [example.com]({SOURCE}).",
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url_citation": {
                                "url": url,
                                "title": title,
                                "content": "Pro is $20 per month, billed yearly.\n[...]\n" + "More about it. " * 100,
                                "start_index": 0,
                                "end_index": 0,
                            },
                        }
                        for url, title in ((SOURCE, "Pricing"), (OTHER, "Prices went up"))
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 6000, "completion_tokens": 200, "total_tokens": 6200, "cost": 0.0077},
    }


ANSWERS = {"anthropic": anthropic_answer, "openai": openai_answer, "openrouter": openrouter_answer}
HOSTS = {"anthropic": "api.anthropic.com", "openai": "api.openai.com", "openrouter": "openrouter.ai"}
