from __future__ import annotations

import unittest
from typing import Any, Mapping

from greenapi.pipeline import combine_exit_codes, run_pipeline, select_stages
from greenapi.plugins import PluginError, Registry, StageResult


class FakeStage:
    def __init__(
        self,
        name: str,
        result: StageResult,
        calls: list[str],
    ) -> None:
        self.name = name
        self.result = result
        self.calls = calls
        self.needs: tuple[str, ...] = ()
        self.provides: tuple[str, ...] = ()

    def run(self, context: Mapping[str, Any]) -> StageResult:
        self.calls.append(self.name)
        return self.result


class PipelineTests(unittest.TestCase):
    def test_selects_stages_in_fixed_order(self) -> None:
        stages = select_stages(
            only=["mock", "endpoints", "record"],
            skip=["record"],
        )
        self.assertEqual(stages, ("endpoints", "mock"))

    def test_rejects_unknown_and_reversed_stage_ranges(self) -> None:
        with self.assertRaises(PluginError):
            select_stages(only=["unknown"])
        with self.assertRaises(PluginError):
            select_stages(from_stage="replay", to_stage="record")

    def test_runs_in_order_and_combines_gate_exit_codes(self) -> None:
        calls: list[str] = []
        completed: list[str] = []
        registry = Registry()
        for name, code in (("endpoints", 1), ("record", 2), ("mock", 3)):
            registry.register(
                "stage",
                name,
                FakeStage(name, StageResult("ok", "complete", exit_code=code), calls),
            )

        result = run_pipeline(
            registry,
            only=["mock", "record", "endpoints"],
            on_stage_complete=lambda name, *_: completed.append(name),
        )

        self.assertEqual(calls, ["endpoints", "record", "mock"])
        self.assertEqual(completed, calls)
        self.assertEqual(result.exit_code, 3)

    def test_failed_stage_stops_pipeline_and_uses_environment_exit_code(self) -> None:
        calls: list[str] = []
        registry = Registry()
        registry.register(
            "stage",
            "endpoints",
            FakeStage("endpoints", StageResult("failed", "failed"), calls),
        )
        registry.register(
            "stage",
            "record",
            FakeStage("record", StageResult("ok", "should not run"), calls),
        )

        result = run_pipeline(registry, only=["endpoints", "record"])

        self.assertEqual(calls, ["endpoints"])
        self.assertEqual(result.exit_code, 6)

    def test_combines_exit_code_precedence(self) -> None:
        self.assertEqual(combine_exit_codes([1, 2, 3, 4]), 4)
        self.assertEqual(combine_exit_codes([2, 6]), 6)
        self.assertEqual(combine_exit_codes([4, 130]), 130)


if __name__ == "__main__":
    unittest.main()
