"""Own APIs (ADR 0060): an app the organization connected by its address and a key. No database here:

- `address`: where a call goes, and what a bot may not put in it;
- `key`: how the key travels, and stays unseen;
- `calls`: asking the API, telling what came of it truthfully, and fetching its description;
- `description`: reading and searching an API's own OpenAPI description.

`services/own_api_service.py` keeps them; `services/own_api_tools.py` makes them bot tools."""
