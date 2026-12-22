#!/usr/bin/env python3
"""Schema and regex fixture tests for static-analysis/opengrep/legacy-rules.yaml."""

from pathlib import Path
import re
import unittest

import yaml

RULES_PATH = Path(__file__).resolve().parent.parent / "legacy-rules.yaml"

EXPECTED_RULE_IDS = {
    "legacy-org-x-evor",
    "legacy-org-haitaopanhq",
    "legacy-org-cloud-neutral-toolkit",
    "legacy-org-ai-workspace-services",
    "legacy-gcp-project-xzerolab",
    "legacy-action-returntocorp-semgrep",
    "retired-gateway-apisix",
    "gha-unverified-curl-tar-binary",
}

REQUIRED_FIELDS = {"id", "languages", "severity", "message", "metadata", "paths"}
ALLOWED_SEVERITIES = {"ERROR", "WARNING", "INFO"}
REQUIRED_EXCLUDES = {
    "docs/archive/**",
    "CHANGELOG*",
    "*.lock",
    "static-analysis/opengrep/**",
}

# Positive fixtures MUST trigger the rule; negative fixtures MUST NOT trigger.
FIXTURES = {
    "legacy-org-x-evor": {
        "positive": [
            "image: ghcr.io/x-evor/accounts:latest",
            "NEXT_PUBLIC_GISCUS_REPO=x-evor/console.svc.plus",
            "https://github.com/x-evor/charts",
        ],
        "negative": [
            "image: ghcr.io/shipyard-kit/accounts:v1.0.0",
            "fx-evor_custom",
            "prefix-x-evor-like",
            "owner: cloud-neutral-infra",
        ],
    },
    "legacy-org-haitaopanhq": {
        "positive": [
            "git clone https://github.com/haitaopanhq/demo.git",
            "maintainer: HaitaoPanHQ",
        ],
        "negative": [
            "git clone https://github.com/shipyard-kit/portal.git",
            "author: shipyard-kit",
        ],
    },
    "legacy-org-cloud-neutral-toolkit": {
        "positive": [
            "NEXT_PUBLIC_GISCUS_REPO=cloud-neutral-toolkit/console.svc.plus",
            "https://github.com/cloud-neutral-toolkit/gitops.git",
        ],
        "negative": [
            "https://github.com/cloud-neutral-infra/gitops.git",
            "https://github.com/shipyard-kit/portal.git",
        ],
    },
    "legacy-org-ai-workspace-services": {
        "positive": [
            "repository: ai-workspace-services/accounts",
            "ghcr.io/ai-workspace-services/billing-service:sha-abc123",
            "https://github.com/ai-workspace-services/knowledge.git",
        ],
        "negative": [
            "repository: shipyard-kit/accounts",
            "ghcr.io/shipyard-kit/billing-service:sha-abc123",
        ],
    },
    "legacy-gcp-project-xzerolab": {
        "positive": [
            "project_id: xzerolab-460809",
            "gcr.io/xzerolab/app:v1",
            "CLOUDSDK_CORE_PROJECT=xzerolab-prod",
        ],
        "negative": [
            "project_id: svc-plus-prod-env",
            "label: myxzerolabcustom",
        ],
    },
    "legacy-action-returntocorp-semgrep": {
        "positive": [
            "uses: returntocorp/semgrep-action@v1",
            "image: returntocorp/semgrep:1.90.0",
        ],
        "negative": [
            "image: opengrep/opengrep:latest",
            "name: Run Opengrep static analysis",
        ],
    },
    "retired-gateway-apisix": {
        "positive": [
            "- import_playbook: deploy_apisix.yml",
            "roles:\n  - roles/vhosts/apisix_service",
            "image: apache/apisix:3.11.0",
            "APISIX_AI_GATEWAY_URL=https://apigw.example.com",
            "name: xconnect-apisix.service",
            "helm upgrade --install apisix apisix/apisix",
        ],
        "negative": [
            "V2 不部署 APISIX，也不引入公共池。",
            "Caddy → Xray Unix socket 直连，无中间 APISIX。",
            "gateway_engine: fluxgate",
            "roles:\n  - roles/vhosts/fluxgate",
        ],
    },
    "gha-unverified-curl-tar-binary": {
        "positive": [
            "- name: Install gitleaks\n  run: |\n    curl -fsSL -o gitleaks.tar.gz https://example.com/gitleaks.tar.gz\n    tar -xzf gitleaks.tar.gz gitleaks\n",
            "- name: Pipe install\n  run: curl -fsSL https://example.com/tool.tar.gz | tar -xz\n",
            "- name: Long extract\n  run: |\n    curl -sSL https://example.com/a.tgz -o a.tgz\n    tar --extract -f a.tgz\n",
        ],
        "negative": [
            "- name: Install gitleaks verified\n  run: |\n    curl -fsSL -o gitleaks.tar.gz https://example.com/gitleaks.tar.gz\n    echo \"5bc41815076e6ed6ef8fbecc9d9b75bcae31f39029ceb55da08086315316e3ba  gitleaks.tar.gz\" | sha256sum -c -\n    tar -xzf gitleaks.tar.gz gitleaks\n",
            "- name: Check with --check\n  run: |\n    curl -fsSL -o tool.tar.gz https://example.com/tool.tar.gz\n    sha256sum --check tool.tar.gz.sha256\n    tar -xzf tool.tar.gz\n",
            "- name: Health check\n  run: curl -fsSL https://api.example.com/health\n- name: Unpack local cache\n  run: tar -xzf cached.tar.gz\n",
        ],
    },
}


def load_rules():
    data = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "Rule file must deserialize to a mapping"
    assert isinstance(data.get("rules"), list), "Rule file must contain a 'rules' list"
    return data["rules"]


def rule_matches(rule, text):
    """Evaluate generic pattern-regex / patterns (with pattern-not-regex) like Opengrep."""
    if "pattern-regex" in rule:
        return re.search(rule["pattern-regex"], text) is not None

    patterns = rule.get("patterns", [])
    positive_patterns = [p["pattern-regex"] for p in patterns if "pattern-regex" in p]
    negative_patterns = [p["pattern-not-regex"] for p in patterns if "pattern-not-regex" in p]
    assert positive_patterns, f"Rule {rule['id']} has no pattern-regex"

    for pos in positive_patterns:
        matches = list(re.finditer(pos, text))
        if not matches:
            return False
        surviving = []
        for match in matches:
            span = match.group(0)
            if not any(re.search(neg, span) for neg in negative_patterns):
                surviving.append(match)
        if not surviving:
            return False
    return True


class TestOpengrepLegacyRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()
        cls.rules_by_id = {rule["id"]: rule for rule in cls.rules}

    def test_expected_unique_rule_ids(self):
        ids = [rule["id"] for rule in self.rules]
        self.assertEqual(len(ids), len(set(ids)), "Rule IDs must be unique")
        self.assertEqual(set(ids), EXPECTED_RULE_IDS)

    def test_required_fields_and_schema(self):
        for rule in self.rules:
            with self.subTest(rule=rule.get("id")):
                missing = REQUIRED_FIELDS - set(rule.keys())
                self.assertFalse(missing, f"Missing fields: {missing}")
                self.assertIn("generic", rule["languages"])
                self.assertIn(rule["severity"], ALLOWED_SEVERITIES)
                self.assertTrue(rule["message"].strip())
                self.assertIsInstance(rule["metadata"], dict)
                self.assertTrue(rule["metadata"].get("remediation"))
                excludes = set(rule["paths"].get("exclude", []))
                self.assertTrue(
                    REQUIRED_EXCLUDES.issubset(excludes),
                    f"Missing required excludes: {REQUIRED_EXCLUDES - excludes}",
                )
                has_regex = "pattern-regex" in rule or "patterns" in rule
                self.assertTrue(has_regex, "Rule must define pattern-regex or patterns")

    def test_gha_rule_is_scoped_to_workflows(self):
        rule = self.rules_by_id["gha-unverified-curl-tar-binary"]
        includes = set(rule["paths"].get("include", []))
        self.assertIn(".github/workflows/*.yml", includes)
        self.assertIn(".github/workflows/*.yaml", includes)

    def test_all_regexes_compile(self):
        for rule in self.rules:
            with self.subTest(rule=rule["id"]):
                if "pattern-regex" in rule:
                    re.compile(rule["pattern-regex"])
                for clause in rule.get("patterns", []):
                    for key in ("pattern-regex", "pattern-not-regex"):
                        if key in clause:
                            re.compile(clause[key])

    def test_fixture_matching_for_all_rules(self):
        self.assertEqual(set(FIXTURES.keys()), EXPECTED_RULE_IDS)
        for rule_id, cases in FIXTURES.items():
            rule = self.rules_by_id[rule_id]
            for sample in cases["positive"]:
                with self.subTest(rule=rule_id, kind="positive", sample=sample):
                    self.assertTrue(
                        rule_matches(rule, sample),
                        f"Expected rule {rule_id} to MATCH: {sample!r}",
                    )
            for sample in cases["negative"]:
                with self.subTest(rule=rule_id, kind="negative", sample=sample):
                    self.assertFalse(
                        rule_matches(rule, sample),
                        f"Expected rule {rule_id} NOT to match: {sample!r}",
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
