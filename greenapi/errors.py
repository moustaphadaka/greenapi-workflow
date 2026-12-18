"""Exceptions that carry the exit code of the binding CLI contract.

0 ok; 1 endpoint score; 2 ADR; 3 budget or regression; 4 incomplete
observation in strict mode; 5 invalid input; 6 environment; 130 interrupted.
"""

from __future__ import annotations

EXIT_OK = 0
EXIT_ENDPOINT_SCORE = 1
EXIT_ADR = 2
EXIT_BUDGET = 3
EXIT_INCOMPLETE = 4
EXIT_INVALID_INPUT = 5
EXIT_ENVIRONMENT = 6
EXIT_INTERRUPTED = 130


class GreenapiError(RuntimeError):
    """A failure with an exit code and, when known, the fix to apply."""

    exit_code = EXIT_ENVIRONMENT

    def __init__(self, message: str, *, fix: str | None = None) -> None:
        super().__init__(message)
        self.fix = fix

    def describe(self) -> str:
        text = str(self)
        return f"{text}\n  Fix: {self.fix}" if self.fix else text


class InputError(GreenapiError):
    """Invalid configuration, file or request (exit 5)."""

    exit_code = EXIT_INVALID_INPUT


class EnvironmentProblem(GreenapiError):
    """Missing runtime, port in use, unreachable service (exit 6)."""

    exit_code = EXIT_ENVIRONMENT


class Interrupted(GreenapiError):
    """Ctrl+C (exit 130)."""

    exit_code = EXIT_INTERRUPTED
