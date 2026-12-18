from __future__ import annotations

import copy
import unittest
from pathlib import Path

import yaml

from greenapi.arazzo.model import build_document, load_arazzo, validate
from greenapi.errors import EXIT_INVALID_INPUT, InputError
from greenapi.safety import SafetyError, SafetyPolicy

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SPEC_CONSTRUCTS = (
    "sourceDescriptions", "workflows", "workflowId", "steps", "stepId", "operationId", "operationPath",
    "parameters", "requestBody", "replacements", "successCriteria", "onSuccess", "onFailure",
    "retryAfter", "retryLimit", "outputs", "dependsOn", "timeout", "components",
)


def base_document() -> dict:
    return yaml.safe_load((FIXTURES / "arazzo.yaml").read_text())


class LoadingTests(unittest.TestCase):
    def test_loads_fixture_and_resolves_operations(self) -> None:
        document = load_arazzo(FIXTURES / "arazzo.yaml")
        self.assertEqual(document.version, "1.0.1")
        step = document.workflow("getWidget")["steps"][0]
        resolved = document.resolve_operation(step)
        self.assertEqual((resolved.source, resolved.method, resolved.path, resolved.operation_id),
                         ("widgets", "GET", "/widgets/{widgetId}", "getWidget"))
        for reference in ("$sourceDescriptions.widgets.getWidget", "getWidget"):
            self.assertEqual(document.resolve_operation({"stepId": "s", "operationId": reference}).path, "/widgets/{widgetId}")
        by_path = document.resolve_operation(
            {"stepId": "s", "operationPath": "{$sourceDescriptions.widgets.url}#/paths/~1widgets~1{widgetId}/get"}
        )
        self.assertEqual(by_path.operation_id, "getWidget")

    def test_accepts_1_1_0_step_additions(self) -> None:
        data = base_document()
        data["arazzo"] = "1.1.0"
        step = data["workflows"][0]["steps"][0]
        data["workflows"][0]["steps"].append({**copy.deepcopy(step), "stepId": "again", "dependsOn": ["fetchWidget"], "timeout": 500})
        document = build_document(data, base=FIXTURES / "arazzo.yaml")
        self.assertEqual(document.workflow()["steps"][1]["timeout"], 500)

    def test_refused_constructs_exit_5_and_name_the_construct(self) -> None:
        cases = {
            "arazzo version 2.0.0": lambda d: d.__setitem__("arazzo", "2.0.0"),
            "type 'arazzo'": lambda d: d["sourceDescriptions"][0].__setitem__("type", "arazzo"),
            "criterion type 'jsonpath'": lambda d: d["workflows"][0]["steps"][0]["successCriteria"].append(
                {"context": "$response.body", "condition": "$.id", "type": "jsonpath"}),
            "dependsOn 'nope'": lambda d: d["workflows"][0]["steps"][0].__setitem__("dependsOn", ["nope"]),
            "timeout must be": lambda d: d["workflows"][0]["steps"][0].__setitem__("timeout", "1s"),
            "goto target 'missing'": lambda d: d["workflows"][0]["steps"][0].__setitem__(
                "onSuccess", [{"name": "x", "type": "goto", "stepId": "missing"}]),
        }
        for expected, mutate in cases.items():
            with self.subTest(expected=expected):
                data = base_document()
                mutate(data)
                with self.assertRaises(InputError) as refused:
                    build_document(data, base=FIXTURES / "arazzo.yaml")
                self.assertEqual(refused.exception.exit_code, EXIT_INVALID_INPUT)
                self.assertIn(expected, str(refused.exception))

    def test_remote_sources_need_an_allow_listed_host(self) -> None:
        data = base_document()
        data["sourceDescriptions"][0]["url"] = "https://specs.example.org/openapi.yaml"
        with self.assertRaises(SafetyError):
            build_document(data, policy=SafetyPolicy(allow_hosts=("127.0.0.1",)))

    def test_validation_reports_duplicates(self) -> None:
        data = base_document()
        data["workflows"][0]["steps"].append(copy.deepcopy(data["workflows"][0]["steps"][0]))
        self.assertIn("workflow 'getWidget' has duplicate stepIds", validate(data))

    def test_construct_names_match_the_specification(self) -> None:
        # Names as written in the Arazzo Specification (1.0.1 and 1.1.0).
        source = (Path(__file__).resolve().parents[2] / "greenapi" / "arazzo" / "model.py").read_text()
        runner = (Path(__file__).resolve().parents[2] / "greenapi" / "arazzo" / "runner.py").read_text()
        for name in SPEC_CONSTRUCTS:
            with self.subTest(construct=name):
                self.assertTrue(f'"{name}"' in source or f'"{name}"' in runner)


if __name__ == "__main__":
    unittest.main()
