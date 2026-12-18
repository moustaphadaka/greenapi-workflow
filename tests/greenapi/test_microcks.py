from __future__ import annotations

import http.client
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from greenapi.errors import EXIT_INVALID_INPUT, InputError
from greenapi.har import load_har
from greenapi.observers.microcks import (
    HASH_LABEL,
    MicrocksAdapter,
    MicrocksClient,
    bundle_openapi,
    content_hash,
    operation_probe_paths,
    split_har_for_microcks,
)
from greenapi.observers.recorder import RecordingProxy
from greenapi.safety import KeyedHasher, SafetyPolicy

from tests.greenapi.fake_microcks import FakeMicrocks

CONTRACT = Path(__file__).resolve().parents[1] / "fixtures" / "contracts" / "pricing.openapi.yaml"


def get(url: str, method: str = "GET", body: bytes | None = None, headers: dict | None = None):
    parts = urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    try:
        connection.request(method, parts.path + (f"?{parts.query}" if parts.query else ""), body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


class BundleTests(unittest.TestCase):
    def test_external_refs_are_inlined(self) -> None:
        bundled = bundle_openapi(CONTRACT)
        schema = bundled["paths"]["/tarifs/{productId}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        self.assertEqual(schema["properties"]["currency"], {"type": "string", "enum": ["EUR", "USD"]})
        self.assertNotIn("$ref", json.dumps(bundled))

    def test_content_hash_ignores_the_greenapi_label(self) -> None:
        bundled = bundle_openapi(CONTRACT)
        labelled = json.loads(json.dumps(bundled))
        labelled["info"]["x-microcks"] = {"labels": {HASH_LABEL: "x"}}
        self.assertEqual(content_hash(bundled), content_hash(labelled))

    def test_probe_paths_use_parameter_examples(self) -> None:
        self.assertEqual(operation_probe_paths(bundle_openapi(CONTRACT)), ["/tarifs/P-001"])


class AdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakeMicrocks().start()
        self.addCleanup(self.fake.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def adapter(self, **kwargs) -> MicrocksAdapter:
        return MicrocksAdapter(MicrocksClient(self.fake.base_url), flush_delay_s=0, **kwargs)

    def test_import_resolves_mock_urls_that_answer_examples(self) -> None:
        adapter = self.adapter(work_dir=Path(self.temp.name))
        record = adapter.import_contract("pricing", CONTRACT)
        self.assertEqual((record.service, record.version, record.reused), ("Pricing API", "1.0.0", False))
        self.assertEqual(self.fake.uploads, [("pricing.yaml", True)])
        url = adapter.mock_url("pricing")
        self.assertEqual(url, f"{self.fake.base_url}/rest/Pricing%20API/1.0.0")
        status, headers, body = get(url + "/tarifs/P-002")
        self.assertEqual((status, json.loads(body)["amount"]), (200, 80))
        self.assertEqual(headers["ETag"], '"tarif-p002-v1"')
        self.assertEqual(adapter.check_mocks({"pricing": "/tarifs/P-001"}), [])
        uploaded = yaml.safe_load((Path(self.temp.name) / "pricing.bundled.yaml").read_text())
        self.assertEqual(uploaded["info"]["x-microcks"]["labels"][HASH_LABEL], content_hash(bundle_openapi(CONTRACT))[:63])

    def test_same_content_is_reused_and_other_content_never_overwritten_on_named(self) -> None:
        self.adapter().import_contract("pricing", CONTRACT)
        named = self.adapter(named=True)
        record = named.import_contract("pricing", CONTRACT)
        self.assertTrue(record.reused)
        self.assertEqual(len(self.fake.uploads), 1)
        changed = Path(self.temp.name) / "pricing-changed.yaml"
        document = bundle_openapi(CONTRACT)
        document["paths"]["/tarifs/{productId}"]["get"]["summary"] = "changed"
        changed.write_text(yaml.safe_dump(document))
        with self.assertRaises(InputError) as refused:
            self.adapter(named=True, allow_import_on_named=True).import_contract("pricing", changed)
        self.assertEqual(refused.exception.exit_code, EXIT_INVALID_INPUT)
        self.assertIn("never overwrites", str(refused.exception))
        self.assertEqual(len(self.fake.uploads), 1)

    def test_named_instance_needs_explicit_permission_and_is_cleaned(self) -> None:
        with self.assertRaises(InputError) as refused:
            self.adapter(named=True).import_contract("pricing", CONTRACT)
        self.assertIn("allow_import_on_named", refused.exception.describe())
        named = self.adapter(named=True, allow_import_on_named=True)
        named.import_contract("pricing", CONTRACT)
        self.assertEqual(named.cross_check, "unreliable")
        self.assertEqual(named.cleanup(), [])
        self.assertEqual(len(self.fake.deleted), 1)
        self.assertEqual(self.fake.services, {})

    def test_removal_failure_is_reported_as_residue(self) -> None:
        named = self.adapter(named=True, allow_import_on_named=True)
        named.import_contract("pricing", CONTRACT)
        self.fake.fail_delete = True
        self.assertEqual(named.cleanup(), ["Pricing API:1.0.0"])
        self.assertFalse(named.report()["imports"][0]["removed"])

    def test_session_delta_waits_for_the_flush_delay(self) -> None:
        self.fake.flush_delay_s = 0.2
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            import time
            time.sleep(seconds)

        adapter = MicrocksAdapter(MicrocksClient(self.fake.base_url), flush_delay_s=0.3, sleep=sleep)
        adapter.import_contract("pricing", CONTRACT)
        get(adapter.mock_url("pricing") + "/tarifs/P-001")  # endpoints-stage call, outside the session
        import time
        time.sleep(0.25)
        before = adapter.snapshot()
        self.assertEqual(before, {"Pricing API:1.0.0": 1})
        for product in ("P-001", "P-002", "P-001"):
            get(adapter.mock_url("pricing") + f"/tarifs/{product}")
        self.assertEqual(adapter.session_delta(before), {"Pricing API:1.0.0": 3})
        self.assertEqual(waits, [0.3])

    def test_secondary_examples_and_recorded_har_mocks(self) -> None:
        adapter = self.adapter()
        adapter.import_contract("pricing", CONTRACT)
        examples = Path(self.temp.name) / "pricing.examples.yaml"
        examples.write_text(yaml.safe_dump({
            "apiVersion": "mocks.microcks.io/v1alpha1", "kind": "APIExamples",
            "metadata": {"name": "Pricing API", "version": "1.0.0"},
            "operations": {"GET /tarifs/{productId}": {"P-003": {
                "request": {"parameters": {"productId": "P-003"}},
                "response": {"status": 200, "mediaType": "application/json", "body": {"productId": "P-003", "amount": 1}},
            }}},
        }))
        adapter.import_secondary("pricing", examples)
        status, _, body = get(adapter.mock_url("pricing") + "/tarifs/P-003")
        self.assertEqual((status, json.loads(body)["amount"]), (200, 1))

        # A recording made with body capture on becomes a per-dependency HAR.
        upstream = FakeMicrocks().start()
        self.addCleanup(upstream.stop)
        upstream.register(bundle_openapi(CONTRACT), "")
        hasher = KeyedHasher(b"k" * 32)
        proxy = RecordingProxy(policy=SafetyPolicy(capture_bodies=True), hasher=hasher, log=lambda m: None)
        self.addCleanup(proxy.stop)
        route = proxy.add_route("pricing", f"{upstream.base_url}/rest/Pricing%20API/1.0.0", direction="egress",
                                mode="real", templates=["/tarifs/{productId}"])
        har = Path(self.temp.name) / "record.har"
        proxy.open_session("record", path=har)
        get(route.url + "/tarifs/P-002")
        proxy.close_session()
        written = split_har_for_microcks(har, Path(self.temp.name) / "mocks", {"pricing": ("Pricing API", "1.0.0")},
                                         {"pricing": "/rest/Pricing%20API/1.0.0"})
        split = load_har(written["pricing"])
        self.assertTrue(split["log"]["comment"].startswith("microcksId: Pricing API:1.0.0"))
        self.assertIn("apiPrefix: /rest/Pricing%20API/1.0.0", split["log"]["comment"])
        adapter.import_secondary("pricing", written["pricing"])
        self.assertEqual(self.fake.uploads[-1], ("pricing.har", False))

    def test_recordings_without_body_capture_cannot_become_mocks(self) -> None:
        har = Path(self.temp.name) / "plain.har"
        har.write_text(json.dumps({"log": {"version": "1.2", "entries": [], "_greenapi": {"capture_bodies": False}}}))
        with self.assertRaises(InputError):
            split_har_for_microcks(har, self.temp.name, {"pricing": ("Pricing API", "1.0.0")})


if __name__ == "__main__":
    unittest.main()
