from __future__ import annotations

import contextlib
import io
import unittest

from greenapi.errors import EXIT_INVALID_INPUT
from greenapi.safety import (
    KeyedHasher,
    PathTemplater,
    SafetyError,
    SafetyPolicy,
    ValueDictionary,
    canonical,
    describe_json_fields,
    flatten_json,
    host_allowed,
    normalise_pointer,
    openapi_path_templates,
    warn_if_exposed,
)


class HostRuleTests(unittest.TestCase):
    def test_exact_and_wildcard_hosts(self) -> None:
        self.assertTrue(host_allowed("http://localhost:8080/x", ["127.0.0.1", "localhost"]))
        self.assertTrue(host_allowed("https://api.example.test/v1", ["*.example.test"]))
        self.assertFalse(host_allowed("https://example.test.evil.org", ["*.example.test"]))
        self.assertFalse(host_allowed("http://evil.org", ["localhost"]))
        self.assertFalse(host_allowed("http://localhost", []))

    def test_policy_refuses_unlisted_hosts_and_writes(self) -> None:
        policy = SafetyPolicy.from_config({"safety": {"allow_hosts": ["127.0.0.1"], "allow_writes": False}})
        policy.check_url("http://127.0.0.1:8080/devis", "GET", purpose="test")
        with self.assertRaises(SafetyError) as refused_host:
            policy.check_url("https://prod.example.org/devis", "GET", purpose="test")
        self.assertEqual(refused_host.exception.exit_code, EXIT_INVALID_INPUT)
        self.assertIn("prod.example.org", str(refused_host.exception))
        with self.assertRaises(SafetyError) as refused_write:
            policy.check_url("http://127.0.0.1:8080/devis", "POST", purpose="test")
        self.assertIn("allow_writes", str(refused_write.exception))

    def test_run_scoped_microcks_is_trusted_for_writes(self) -> None:
        policy = SafetyPolicy(allow_hosts=()).with_trusted("http://127.0.0.1:18585")
        policy.check_url("http://127.0.0.1:18585/rest/Pricing/1.0/tarifs/batch", "POST", purpose="test")
        with self.assertRaises(SafetyError):
            policy.check_url("http://127.0.0.1:9999/x", "GET", purpose="test")

    def test_exposed_bind_warns(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            warn_if_exposed("127.0.0.1", "the recorder")
            self.assertEqual(stderr.getvalue(), "")
            warn_if_exposed("0.0.0.0", "the recorder")
        self.assertIn("NFR-008", stderr.getvalue())


class HashingTests(unittest.TestCase):
    def test_keyed_hash_is_stable_per_key_and_canonical(self) -> None:
        first, second = KeyedHasher(b"a" * 32), KeyedHasher(b"b" * 32)
        self.assertEqual(first.hash("123"), first.hash(123))
        self.assertNotEqual(first.hash("123"), second.hash("123"))
        self.assertEqual(canonical(True), "true")
        self.assertEqual(first.describe("abc"), {"hash": first.hash("abc"), "size": 3, "type": "string"})

    def test_default_key_is_random(self) -> None:
        self.assertNotEqual(KeyedHasher().hash("x"), KeyedHasher().hash("x"))

    def test_secret_fields_are_masked_without_hash(self) -> None:
        hasher = KeyedHasher(b"k" * 32)
        policy = SafetyPolicy(secret_fields=frozenset({"password"}))
        fields = describe_json_fields({"login": "ana", "password": "s3cret"}, hasher, policy)
        by_path = {item["path"]: item for item in fields}
        self.assertEqual(by_path["/password"], {"path": "/password", "type": "string", "masked": True})
        self.assertIn("hash", by_path["/login"])

    def test_value_dictionary_resolves_synthetic_values(self) -> None:
        hasher = KeyedHasher(b"k" * 32)
        dictionary = ValueDictionary(hasher)
        dictionary.add({"productId": "P-001", "lines": [{"qty": 2}]}, "inputs:getQuote")
        self.assertEqual(dictionary.resolve(hasher.hash("P-001")), ("P-001", "inputs:getQuote/productId"))
        self.assertEqual(dictionary.resolve(hasher.hash("2")), (2, "inputs:getQuote/lines/0/qty"))
        fields = describe_json_fields({"id": "P-001"}, hasher, dictionary=dictionary)
        self.assertEqual(fields[0]["synthetic"], "P-001")

    def test_flatten_and_normalise(self) -> None:
        self.assertEqual(
            flatten_json({"a": [{"b": 1}], "c/d": 2, "e": {}}),
            [("/a/0/b", 1), ("/c~1d", 2)],
        )
        self.assertEqual(normalise_pointer("/lines/3/price/10"), "/lines/*/price/*")


class TemplaterTests(unittest.TestCase):
    def test_openapi_templates_win_by_specificity(self) -> None:
        templater = PathTemplater(
            openapi_path_templates({"paths": {"/tarifs/{productId}": {}, "/tarifs/batch": {}, "/devis/{id}/statut": {}}})
        )
        self.assertEqual(templater.template("/tarifs/batch"), ("/tarifs/batch", []))
        self.assertEqual(templater.template("/tarifs/P-001?x=1"), ("/tarifs/{productId}", [("productId", "P-001")]))
        self.assertEqual(templater.template("/devis/D-7/statut"), ("/devis/{id}/statut", [("id", "D-7")]))

    def test_fallback_heuristics(self) -> None:
        templater = PathTemplater()
        self.assertEqual(templater.template("/api/v2/clients/42"), ("/api/v2/clients/{id}", [("id", "42")]))
        template, params = templater.template("/x/9f3c1d2e-aaaa-bbbb-cccc-123456789012/y/C-001")
        self.assertEqual(template, "/x/{id}/y/{id2}")
        self.assertEqual(len(params), 2)
        self.assertEqual(templater.template("/health"), ("/health", []))


if __name__ == "__main__":
    unittest.main()
