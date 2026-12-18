from __future__ import annotations

import unittest

from greenapi.arazzo.expressions import (
    EvalContext,
    ExpressionError,
    RequestData,
    ResponseData,
    UnsupportedConstruct,
    evaluate_condition,
    evaluate_criterion,
    interpolate,
    resolve,
)
from greenapi.errors import EXIT_INVALID_INPUT


def context() -> EvalContext:
    return EvalContext(
        inputs={"customerId": "C-0001", "address": {"city": "Lille"}, "qty": 2},
        steps={"createQuote": {"outputs": {"quoteId": "D-42", "doc": {"lines": [{"sku": "P-001"}]}}}},
        workflows={"login": {"inputs": {"user": "ana"}, "outputs": {"token": "t-1"}}},
        outputs={"total": 120.5},
        components={"parameters": {"lang": {"name": "lang", "in": "query", "value": "fr"}}},
        request=RequestData(
            url="http://127.0.0.1:1/devis/D-42?x=1", method="GET", headers={"Accept": "application/json"},
            query={"x": "1"}, path={"id": "D-42"}, body={"a": [1, 2]},
        ),
        response=ResponseData(
            status=200, headers={"Content-Type": "application/json", "X-Count": "3"},
            body={"statut": "PRET", "items": ["a", "b", "c"], "nested": {"k/v": 1, "t~": 2}},
        ),
    )


class ExpressionTests(unittest.TestCase):
    def test_every_supported_form(self) -> None:
        ctx = context()
        cases = {
            "$url": "http://127.0.0.1:1/devis/D-42?x=1",
            "$method": "GET",
            "$statusCode": 200,
            "$request.header.accept": "application/json",
            "$request.query.x": "1",
            "$request.path.id": "D-42",
            "$request.body#/a/1": 2,
            "$response.header.content-type": "application/json",
            "$response.body#/statut": "PRET",
            "$response.body#/items/2": "c",
            "$response.body#/nested/k~1v": 1,
            "$response.body#/nested/t~0": 2,
            "$inputs.customerId": "C-0001",
            "$inputs.address.city": "Lille",
            "$inputs.address#/city": "Lille",
            "$outputs.total": 120.5,
            "$steps.createQuote.outputs.quoteId": "D-42",
            "$steps.createQuote.outputs.doc#/lines/0/sku": "P-001",
            "$workflows.login.outputs.token": "t-1",
            "$workflows.login.inputs.user": "ana",
            "$components.parameters.lang": {"name": "lang", "in": "query", "value": "fr"},
        }
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(resolve(expression, ctx), expected)

    def test_missing_values_and_unsupported_constructs(self) -> None:
        ctx = context()
        with self.assertRaises(ExpressionError):
            resolve("$steps.unknown.outputs.x", ctx)
        with self.assertRaises(UnsupportedConstruct) as unsupported:
            resolve("$sourceDescriptions.api.url", ctx)
        self.assertEqual(unsupported.exception.exit_code, EXIT_INVALID_INPUT)
        self.assertIn("$sourceDescriptions", str(unsupported.exception))
        with self.assertRaises(UnsupportedConstruct):
            resolve("$response.query.x", ctx)

    def test_interpolation(self) -> None:
        ctx = context()
        self.assertEqual(interpolate("Bearer {$workflows.login.outputs.token}", ctx), "Bearer t-1")
        self.assertEqual(interpolate({"id": "$steps.createQuote.outputs.quoteId", "n": ["$inputs.qty", 3]}, ctx),
                         {"id": "D-42", "n": [2, 3]})
        self.assertEqual(interpolate("plain text", ctx), "plain text")


class ConditionTests(unittest.TestCase):
    def test_simple_conditions(self) -> None:
        ctx = context()
        true_conditions = [
            "$statusCode == 200",
            "$statusCode == 200 && $response.body#/statut == 'PRET'",
            "!($statusCode >= 400)",
            "$response.body#/items.length > 2",
            "$response.body#/items[0] == 'a'",
            "$response.header.X-Count == 3",
            "$statusCode < 300 || $response.body#/missing == 'x'",
            "$response.body#/missing != 'x'",
            "$inputs.qty >= 2.0",
            "$response.body#/statut != null",
        ]
        for condition in true_conditions:
            with self.subTest(condition=condition):
                self.assertTrue(evaluate_condition(condition, ctx))
        for condition in ["$statusCode == 201", "$response.body#/missing == 'x'", "$response.body#/statut == 'EN_COURS'"]:
            with self.subTest(condition=condition):
                self.assertFalse(evaluate_condition(condition, ctx))

    def test_unsupported_condition_syntax_names_the_construct(self) -> None:
        with self.assertRaises(UnsupportedConstruct) as error:
            evaluate_condition("$statusCode === 200", context())
        self.assertIn("===", str(error.exception))

    def test_criterion_types(self) -> None:
        ctx = context()
        self.assertTrue(evaluate_criterion({"condition": "$statusCode == 200"}, ctx))
        self.assertTrue(evaluate_criterion({"context": "$response.body#/statut", "condition": "^PR", "type": "regex"}, ctx))
        with self.assertRaises(UnsupportedConstruct) as jsonpath:
            evaluate_criterion({"context": "$response.body", "condition": "$[?count(@.items) > 0]", "type": "jsonpath"}, ctx)
        self.assertIn("jsonpath", str(jsonpath.exception))


if __name__ == "__main__":
    unittest.main()
