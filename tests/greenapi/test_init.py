"""P10-T04: greenapi init on sample project layouts."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import textwrap
import unittest
from datetime import date
from pathlib import Path

import yaml

from greenapi.cli import main
from greenapi.config import load_config
from greenapi.errors import EXIT_INVALID_INPUT, InputError
from greenapi.scaffold import (
    clean_url,
    dependency_name,
    detect,
    doctor_results,
    initialise,
    iter_env_lines,
    parse_properties,
    relaxed_env_name,
)

AGENT = "/opt/greenapi-cache/agents/opentelemetry-javaagent.jar"
SECRETS = ("s3cret", "apikey=", "abcd1234", "jdbc:", "user:", "hunter2")

POM = """\
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>3.3.4</version>
  </parent>
  <groupId>fr.example</groupId>
  <artifactId>quote-api</artifactId>
  <version>1.2.0</version>
  <dependencies>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-actuator</artifactId></dependency>
    <dependency><groupId>org.springdoc</groupId><artifactId>springdoc-openapi-starter-webmvc-ui</artifactId></dependency>
  </dependencies>
</project>
"""

PROPERTIES = """\
server.port=${PORT:8095}
spring.application.name=quote-api
clients.api.base-url=${CLIENTS_API_URL:http://user:s3cret@clients.internal:9001/v1?apikey=abc}
app.services.tarification.url=http://tarification.internal:9002
documents.endpoint=${DOCS_URL}
spring.datasource.url=jdbc:postgresql://db:5432/quotes
spring.datasource.password=hunter2
payment.api.token=abcd1234
auth.server.url=https://login.example/oauth
management.endpoints.web.exposure.include=health
"""

PROD_PROFILE = """\
clients:
  api:
    base-url: https://clients.prod.example
"""

COMPOSE = """\
services:
  app:
    build: .
    ports: ["8095:8095"]
    environment:
      CLIENTS_API_URL: http://clients:9001
      DB_PASSWORD: hunter2
  clients:
    image: example/clients:1
  db:
    image: postgres:16
"""


def openapi(title: str, version: str = "3.0.3") -> str:
    return f"openapi: {version}\ninfo:\n  title: {title}\n  version: '1'\npaths: {{}}\n"


def write(root: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")
    return root


class LayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def spring_maven(self) -> Path:
        return write(self.root / "quote-api", {
            "pom.xml": POM,
            "mvnw": "#!/bin/sh\n",
            "src/main/resources/application.properties": PROPERTIES,
            "src/main/resources/application-prod.yml": PROD_PROFILE,
            "src/main/resources/static/openapi.yaml": openapi("Quote API"),
            "contracts/clients.openapi.yaml": openapi("Clients API"),
            "contracts/tarification-api.yaml": openapi("Tarification"),
            "journeys/getQuote.arazzo.yaml": "arazzo: 1.0.1\ninfo: {title: q, version: '1'}\nsourceDescriptions: []\n"
                                             "workflows:\n  - workflowId: getQuote\n    steps: []\n",
            "recordings/session.har": json.dumps({"log": {"entries": []}}),
            "docker-compose.yml": COMPOSE,
            "docs/adr/0001-use-greenapi.md": "# ADR 1\n",
            "target/quote-api-1.2.0.jar": "built",
            "node_modules/x/openapi.yaml": openapi("Ignored"),
        })

    def test_spring_boot_maven_layout(self) -> None:
        project = self.spring_maven()
        result = initialise(project, project / "greenapi.yaml", today=date(2026, 12, 18), agent_jar=AGENT)
        config = yaml.safe_load(result.text)
        self.assertEqual(config["project"]["name"], "quote-api")
        target = config["target"]
        self.assertEqual(target["url"], "http://127.0.0.1:8095")
        self.assertEqual(target["openapi"], "src/main/resources/static/openapi.yaml")
        self.assertEqual(target["start"]["command"], "java -jar target/quote-api-1.2.0.jar")
        self.assertEqual(target["start"]["health"], "/actuator/health")
        self.assertTrue(target["java_agent"])
        dependencies = {entry["name"]: entry for entry in config["dependencies"]}
        self.assertEqual(set(dependencies), {"clients", "tarification", "documents"})
        for entry in dependencies.values():
            self.assertEqual(entry["mode"], "mock")
            self.assertIsNone(entry["url"])
        self.assertEqual(dependencies["clients"]["env"], "CLIENTS_API_URL")
        self.assertEqual(dependencies["clients"]["contract"], "contracts/clients.openapi.yaml")
        self.assertEqual(dependencies["tarification"]["env"], "APP_SERVICES_TARIFICATION_URL")
        self.assertEqual(dependencies["tarification"]["contract"], "contracts/tarification-api.yaml")
        self.assertEqual(dependencies["documents"]["env"], "DOCS_URL")
        self.assertIsNone(dependencies["documents"]["contract"])
        self.assertIn("TODO: set contract", result.text)
        self.assertEqual(config["journeys"], [{"id": "getQuote", "arazzo": "journeys/getQuote.arazzo.yaml", "inputs": None, "repeat": 3}])
        self.assertEqual(config["record"]["source"], "har")
        self.assertEqual(config["record"]["har"], "recordings/session.har")
        self.assertEqual(config["endpoints"]["adr_dir"], "docs/adr")
        self.assertEqual(config["services"]["ports"], {"ingress": 18600, "clients": 18601, "tarification": 18602,
                                                       "documents": 18603, "collector": 14318})
        self.assertIn("real mode is an explicit edit: mode: real, url: http://clients.internal:9001/v1", result.text)
        self.assertIn("repeats dependency clients", " ".join(result.detection.notes))
        self.assertNotIn("Ignored", result.text)

    def test_never_copies_secrets(self) -> None:
        project = self.spring_maven()
        result = initialise(project, project / "greenapi.yaml", agent_jar=AGENT)
        for secret in SECRETS:
            self.assertNotIn(secret, result.text)
            self.assertNotIn(secret, json.dumps(result.environment))
        self.assertNotIn("login.example", result.text)
        self.assertIsNone(yaml.safe_load(result.text)["target"]["auth"]["bearer_env"])

    def test_generated_file_validates_and_runs_doctor_checks(self) -> None:
        project = self.spring_maven()
        result = initialise(project, project / "greenapi.yaml", agent_jar=AGENT)
        loaded = load_config(result.path, environment={})
        self.assertEqual(loaded.values["profile"], "local")
        results = doctor_results(result.path, which=lambda name: None, port_busy=lambda port: False)
        names = {item.name: item for item in results}
        self.assertEqual(names["configuration files"].status, "pass")
        self.assertEqual(names["safety"].status, "pass")
        self.assertEqual(names["container runtime"].status, "fail")

    def test_environment_lines_in_powershell_and_posix(self) -> None:
        project = self.spring_maven()
        result = initialise(project, project / "greenapi.yaml", agent_jar=AGENT)
        self.assertEqual(result.environment["CLIENTS_API_URL"], "http://127.0.0.1:18601")
        self.assertEqual(result.environment["APP_SERVICES_TARIFICATION_URL"], "http://127.0.0.1:18602")
        self.assertEqual(result.environment["JAVA_TOOL_OPTIONS"], f"-javaagent:{AGENT}")
        self.assertEqual(result.environment["OTEL_EXPORTER_OTLP_ENDPOINT"], "http://127.0.0.1:14318")
        shells = dict(iter_env_lines(result.environment))
        self.assertIn("$env:CLIENTS_API_URL = 'http://127.0.0.1:18601'", shells["PowerShell"])
        self.assertIn("export CLIENTS_API_URL='http://127.0.0.1:18601'", shells["POSIX shells (bash, zsh)"])

    def test_openapi_only_layout(self) -> None:
        project = write(self.root / "plain", {"api/openapi.json": json.dumps({"openapi": "3.1.0", "info": {"title": "Plain", "version": "1"}, "paths": {}})})
        result = initialise(project, project / "greenapi.yaml", agent_jar=AGENT)
        config = yaml.safe_load(result.text)
        self.assertEqual(config["target"]["openapi"], "api/openapi.json")
        self.assertFalse(config["target"]["java_agent"])
        self.assertIsNone(config["target"]["start"]["command"])
        self.assertEqual(config["services"]["collector"]["mode"], "off")
        self.assertEqual(config["dependencies"], [])
        self.assertEqual(config["journeys"][0]["id"], "plain")
        self.assertNotIn("JAVA_TOOL_OPTIONS", result.environment)
        load_config(result.path, environment={})

    def test_gradle_kotlin_layout_with_yaml_properties(self) -> None:
        project = write(self.root / "pricing", {
            "settings.gradle.kts": 'rootProject.name = "pricing"\n',
            "build.gradle.kts": 'plugins { id("org.springframework.boot") version "3.3.4" }\nversion = "0.3.0"\n',
            "src/main/resources/application.yml": """\
                server:
                  port: 9090
                  servlet:
                    context-path: /pricing
                spring:
                  application:
                    name: pricing-service
                partners:
                  quotes:
                    base-url: ${QUOTES_URL:http://localhost:7001}
                ---
                spring:
                  config:
                    activate:
                      on-profile: test
                partners:
                  quotes:
                    base-url: http://quotes-test:7001
                """,
        })
        result = initialise(project, project / "greenapi.yaml", agent_jar=AGENT)
        config = yaml.safe_load(result.text)
        self.assertEqual(config["project"]["name"], "pricing-service")
        self.assertEqual(config["target"]["url"], "http://127.0.0.1:9090/pricing")
        self.assertEqual(config["target"]["start"]["command"], "java -jar build/libs/pricing-0.3.0.jar")
        self.assertEqual(config["target"]["start"]["health"], "/")
        self.assertEqual(config["dependencies"], [{"name": "quotes", "contract": None, "mode": "mock", "url": None, "env": "QUOTES_URL"}])

    def test_written_outside_the_project_paths_are_rebased(self) -> None:
        project = self.spring_maven()
        elsewhere = self.root / "config" / "greenapi.yaml"
        result = initialise(project, elsewhere, agent_jar=AGENT)
        config = yaml.safe_load(result.text)
        self.assertEqual(config["target"]["openapi"], "../quote-api/src/main/resources/static/openapi.yaml")
        self.assertEqual(config["target"]["start"]["command"], "java -jar ../quote-api/target/quote-api-1.2.0.jar")
        loaded = load_config(elsewhere, environment={})
        self.assertTrue(Path(loaded.values["dependencies"][0]["contract"]).is_file())

    def test_existing_configuration_is_kept_without_force(self) -> None:
        project = self.spring_maven()
        (project / "greenapi.yaml").write_text("version: 1\n")
        with self.assertRaises(InputError) as refused:
            initialise(project, project / "greenapi.yaml", agent_jar=AGENT)
        self.assertIn("--force", refused.exception.describe())
        self.assertEqual((project / "greenapi.yaml").read_text(), "version: 1\n")
        initialise(project, project / "greenapi.yaml", force=True, agent_jar=AGENT)
        self.assertIn("written by `greenapi init`", (project / "greenapi.yaml").read_text())

    def test_detect_lists_compose_services(self) -> None:
        detection = detect(self.spring_maven())
        self.assertEqual({service.service for service in detection.compose}, {"app", "clients", "db"})
        self.assertEqual(next(service.port for service in detection.compose if service.service == "app"), 8095)


class HelperTests(unittest.TestCase):
    def test_dependency_names_and_env_names(self) -> None:
        self.assertEqual(dependency_name("clients.api.base-url"), "clients")
        self.assertEqual(dependency_name("app.services.tarification.url"), "tarification")
        self.assertEqual(dependency_name("spring.cloud.openfeign.client.config.documents.url"), "documents")
        self.assertEqual(dependency_name("api.url", "http://pricing-service.internal:80"), "pricing")
        self.assertEqual(relaxed_env_name("clients.api.base-url"), "CLIENTS_API_BASEURL")

    def test_clean_url_strips_credentials_query_and_fragment(self) -> None:
        self.assertEqual(clean_url("https://u:p@host.example:8443/v1/?token=x#f"), "https://host.example:8443/v1")
        self.assertIsNone(clean_url("jdbc:postgresql://db/x"))
        self.assertIsNone(clean_url("${NOT_RESOLVED}"))

    def test_properties_parser(self) -> None:
        pairs = parse_properties("# c\na.b = 1\nc.d: two\nlong = x\\\n    y\n! bang\nflag\n")
        self.assertEqual([(key, value) for key, value, _ in pairs], [("a.b", "1"), ("c.d", "two"), ("long", "xy"), ("flag", "")])


class InitCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_init_command_json_and_refusal(self) -> None:
        project = write(self.root / "svc", {"openapi.yaml": openapi("Svc")})
        code, out, err = self.run_cli("--json", "init", "--dir", str(project))
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(Path(payload["config"]), (project / "greenapi.yaml").resolve())
        self.assertIn("doctor", payload)
        self.assertTrue(any("openapi.yaml" in finding for finding in payload["findings"]))
        code, _, err = self.run_cli("init", "--dir", str(project))
        self.assertEqual(code, EXIT_INVALID_INPUT)
        self.assertIn("already exists", err)

    def test_init_command_prints_both_shells(self) -> None:
        project = write(self.root / "spring", {
            "pom.xml": POM,
            "src/main/resources/application.properties": "clients.url=${CLIENTS_URL:http://localhost:9001}\n",
        })
        code, out, err = self.run_cli("init", "--dir", str(project))
        self.assertEqual(code, 0, err)
        self.assertIn("$env:CLIENTS_URL = 'http://127.0.0.1:18601'", out)
        self.assertIn("export CLIENTS_URL='http://127.0.0.1:18601'", out)
        self.assertIn("Checks (greenapi doctor):", out)


if __name__ == "__main__":
    unittest.main()
