"""Slack (ADR 0063): each organization's own app, made from our manifest.

Slack's few calls are written with `httpx`: its own library repeats some by itself when a connection breaks, and then
nobody knows whether a message went out twice."""
