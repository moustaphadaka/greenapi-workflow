from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from greenapi.config import ConfigError, PROFILES, load_config

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_CONFIG = ROOT / "tests/fixtures/greenapi.yaml"


class ConfigTests(unittest.TestCase):
    def test_full_example_matches_schema(self) -> None:
        config = load_config(EXAMPLE_CONFIG)
        self.assertEqual(config.values["project"]["name"], "quote-journey")
        self.assertEqual(config.values["journeys"][0]["id"], "getQuote")

    def test_precedence_and_origins(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text(
                "version: 1\nprofile: demo\nreport:\n  lang: en\n",
                encoding="utf-8",
            )
            config = load_config(
                config_path,
                environment={"GREENAPI_REPORT__LANG": "fr"},
                set_values=["report.lang=en", "report.keep_runs=7"],
                flags={"report": {"lang": "fr"}},
            )

        self.assertEqual(config.values["report"]["lang"], "fr")
        self.assertEqual(config.origins["report.lang"], "command-line")
        self.assertEqual(config.values["report"]["keep_runs"], 7)
        self.assertEqual(config.origins["report.keep_runs"], "--set")

    def test_override_keys_keep_the_case_of_user_maps(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text(
                "version: 1\njourneys:\n  - id: getQuote\nbudgets:\n  getQuote:\n    max_calls: 10\n",
                encoding="utf-8",
            )
            config = load_config(
                config_path,
                environment={
                    "GREENAPI_BUDGETS__GETQUOTE__MAX_WIRE_KB": "100",
                    "GREENAPI_TARGET__START__ENV__QUOTE_VARIANT": "optimise",
                    "GREENAPI_SERVICES__PORTS__CLIENTS": "18601",
                },
                set_values=[
                    "budgets.getQuote.max_calls=5",
                    "TARGET.START.ENV.SERVER_PORT='8095'",
                    "Report.Lang=en",
                ],
            )
        budgets = config.values["budgets"]
        self.assertEqual(budgets, {"getQuote": {"max_calls": 5, "max_wire_kb": 100}})
        self.assertEqual(config.values["target"]["start"]["env"], {"QUOTE_VARIANT": "optimise", "SERVER_PORT": "8095"})
        self.assertEqual(config.values["services"]["ports"], {"clients": 18601})
        self.assertEqual(config.values["report"]["lang"], "en")
        self.assertEqual(config.origins["target.start.env.SERVER_PORT"], "--set")
        self.assertEqual(config.origins["budgets.getQuote.max_wire_kb"], "environment:GREENAPI_BUDGETS__GETQUOTE__MAX_WIRE_KB")

    def test_profile_defaults_and_profile_override(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text("version: 1\n", encoding="utf-8")
            for profile in PROFILES:
                config = load_config(config_path, profile=profile)
                self.assertEqual(config.values["profile"], profile)
            demo_config = load_config(config_path, profile="demo")

        self.assertEqual(demo_config.values["report"]["lang"], "fr")
        self.assertEqual(demo_config.origins["report.lang"], "profile:demo")
        self.assertEqual(demo_config.origins["profile"], "--profile")

    def test_unknown_keys_include_suggestion(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text(
                "version: 1\nreport:\n  lnag: en\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ConfigError, "did you mean 'lang'"):
                load_config(config_path)

    def test_requires_an_integer_schema_version(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text("version: true\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "must be of type integer"):
                load_config(config_path)

    def test_redacts_environment_variable_references(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text(
                "version: 1\ntarget:\n  auth:\n    bearer_env: API_TOKEN\n",
                encoding="utf-8",
            )
            config = load_config(config_path)

        self.assertEqual(config.values["target"]["auth"]["bearer_env"], "API_TOKEN")
        self.assertEqual(
            config.redacted()["target"]["auth"]["bearer_env"],
            "<redacted>",
        )

    def test_resolves_relative_paths_from_config_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text(
                "version: 1\ntarget:\n  openapi: specs/api.yaml\n",
                encoding="utf-8",
            )
            config = load_config(config_path)

        expected = str(Path(temporary_directory) / "specs/api.yaml")
        self.assertEqual(config.values["target"]["openapi"], expected)


if __name__ == "__main__":
    unittest.main()
