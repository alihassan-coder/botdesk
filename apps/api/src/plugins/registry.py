"""The tool registry: every tool from every allowed plugin, under its full name.

Built once at startup from the `PLUGINS` allowlist (ADR 0006: installed never means trusted;
the operator names the plugins, see `loader.py`). Inside BotDesk a tool is `demo.create_note`;
model providers only accept letters, digits, `_` and `-`, so the model sees
`demo__create_note` and the registry maps it back.
"""

from dataclasses import dataclass
from typing import Any

from botdesk_plugin_sdk import PluginManifest, ToolSpec, validate_manifest

from src.plugins import browser, computer, files, follow_ups, platform, team, web, workshop
from src.plugins.browser import BrowserAccess
from src.plugins.computer import ComputerAccess
from src.plugins.core import CORE_PLUGIN_IDS
from src.plugins.files import FileAccess
from src.plugins.follow_ups import FollowUpAccess
from src.plugins.loader import installed_plugins, load_plugins
from src.plugins.platform import PlatformAccess
from src.plugins.web import WebAccess
from src.plugins.workshop import WorkshopAccess

MODEL_NAME_SEPARATOR = "__"


@dataclass(frozen=True)
class RegisteredTool:
    plugin_id: str
    spec: ToolSpec
    version: str = ""  # its plugin's

    @property
    def name(self) -> str:
        return f"{self.plugin_id}.{self.spec.name}"

    @property
    def model_name(self) -> str:
        return f"{self.plugin_id}{MODEL_NAME_SEPARATOR}{self.spec.name}"

    def args_schema(self) -> dict[str, Any]:
        return self.spec.args_model.model_json_schema()

    def for_model(self) -> dict[str, Any]:
        """The tool as an OpenAI-style function definition, which every LangChain chat model's
        `bind_tools` accepts."""
        return {
            "type": "function",
            "function": {
                "name": self.model_name,
                "description": self.spec.description,
                "parameters": self.args_schema(),
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}
        self._plugins: dict[str, PluginManifest] = {}

    def register(self, plugin: PluginManifest) -> None:
        """Add a plugin's tools. Raises `ValueError` (a `PluginError` for a bad manifest) and
        changes nothing if the plugin is invalid or clashes with one already registered."""
        validate_manifest(plugin)
        if plugin.id in self._plugins:
            raise ValueError(f"Plugin {plugin.id!r} is already registered.")
        tools = [RegisteredTool(plugin.id, spec, plugin.version) for spec in plugin.tools]
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"Tool {tool.name!r} is declared twice.")
        self._plugins[plugin.id] = plugin
        self._tools.update({tool.name: tool for tool in tools})

    def extended(self, plugins: list[PluginManifest]) -> "ToolRegistry":
        """A copy with these plugins added (an organization's MCP servers); this one is unchanged."""
        copy = ToolRegistry()
        copy._tools, copy._plugins = dict(self._tools), dict(self._plugins)
        for plugin in plugins:
            copy.register(plugin)
        return copy

    def unregister(self, plugin_id: str) -> None:
        """For tests. A running server never unloads code; organizations switch plugins off as data."""
        self._plugins.pop(plugin_id, None)
        self._tools = {name: tool for name, tool in self._tools.items() if tool.plugin_id != plugin_id}

    def get(self, name: str) -> RegisteredTool | None:
        """Find a tool by its full name (`demo.create_note`) or the model's name (`demo__create_note`)."""
        # Exact full name first, so a full name is never rewritten.
        return self._tools.get(name) or self._tools.get(name.replace(MODEL_NAME_SEPARATOR, ".", 1))

    def tools(self) -> list[RegisteredTool]:
        return list(self._tools.values())

    def plugins(self) -> list[PluginManifest]:
        return list(self._plugins.values())

    def plugin(self, plugin_id: str) -> PluginManifest | None:
        return self._plugins.get(plugin_id)


def build_registry(
    plugin_ids: list[str],
    *,
    files_access: FileAccess | None = None,
    browser_access: BrowserAccess | None = None,
    computer_access: ComputerAccess | None = None,
    platform_access: PlatformAccess | None = None,
    web_access: WebAccess | None = None,
    follow_up_access: FollowUpAccess | None = None,
    workshop_access: WorkshopAccess | None = None,
) -> ToolRegistry:
    """The registry for the allowlisted plugins, found through their entry points.

    A plugin that is installed but broken is skipped (and logged) so one bad plugin can't take
    the API down. An id in `PLUGINS` that no installed package provides is an operator typo, and
    stops startup with a clear message instead of quietly running without the plugin.

    The core plugins (Team, ADR 0014; Files and Browser, ADR 0017; Computer, ADR 0020; Platform,
    ADR 0029; Web, ADR 0038; Follow-ups, ADR 0054) are always registered first. Their ids are reserved: naming one in
    `PLUGINS`, or installing a package that claims one, stops startup. Each `*_access` is what that
    plugin's tools do; without it (a registry built only to read manifests) they fail when called.
    """
    for plugin_id in [*plugin_ids, *installed_plugins()]:
        if plugin_id in CORE_PLUGIN_IDS:
            raise ValueError(f"The plugin id {plugin_id!r} is reserved.")
    registry = ToolRegistry()
    registry.register(team.manifest())
    registry.register(files.manifest(files_access))
    registry.register(browser.manifest(browser_access))
    registry.register(computer.manifest(computer_access))
    registry.register(platform.manifest(platform_access))
    registry.register(web.manifest(web_access))
    registry.register(follow_ups.manifest(follow_up_access))
    registry.register(workshop.manifest(workshop_access))
    for manifest in load_plugins(plugin_ids):
        registry.register(manifest)
    return registry
