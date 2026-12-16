from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from greenapi.plugins import (
    PLUGIN_API,
    PluginApiVersionError,
    PluginError,
    Registry,
    load_plugins,
)


class PluginRegistryTests(unittest.TestCase):
    def test_registers_and_looks_up_plugin(self) -> None:
        registry = Registry()
        plugin = object()
        registry.register("signal_detector", "example", plugin)

        self.assertIs(registry.get("signal_detector", "example"), plugin)
        self.assertEqual(registry.list()[0].origin, "built-in")

    def test_rejects_duplicate_and_unknown_plugins(self) -> None:
        registry = Registry()
        registry.register("stage", "analyze", object())
        with self.assertRaises(PluginError):
            registry.register("stage", "analyze", object())
        with self.assertRaises(PluginError):
            registry.get("stage", "missing")

    def test_loads_configured_plugin_module_outside_package(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            plugin_file = Path(temporary_directory) / "external_plugin.py"
            plugin_file.write_text(
                "\n".join(
                    [
                        f"PLUGIN_API = {PLUGIN_API}",
                        "def register(registry):",
                        "    registry.register('stage', 'external', object())",
                        "    registry.register('signal_detector', 'external-signal', object())",
                    ]
                ),
                encoding="utf-8",
            )
            sys.path.insert(0, temporary_directory)
            try:
                registry = load_plugins(
                    ["external_plugin"],
                    discover_entry_points=False,
                )
            finally:
                sys.path.remove(temporary_directory)
                sys.modules.pop("external_plugin", None)

        records = registry.list()
        self.assertEqual(
            {record.kind for record in records},
            {"stage", "signal_detector"},
        )
        self.assertTrue(
            all(record.origin == "configuration:external_plugin" for record in records)
        )

    def test_rejects_incompatible_plugin_api(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            plugin_file = Path(temporary_directory) / "wrong_api_plugin.py"
            plugin_file.write_text(
                "PLUGIN_API = 2\ndef register(registry):\n    pass\n",
                encoding="utf-8",
            )
            sys.path.insert(0, temporary_directory)
            try:
                with self.assertRaises(PluginApiVersionError):
                    load_plugins(
                        ["wrong_api_plugin"],
                        discover_entry_points=False,
                    )
            finally:
                sys.path.remove(temporary_directory)
                sys.modules.pop("wrong_api_plugin", None)


if __name__ == "__main__":
    unittest.main()
