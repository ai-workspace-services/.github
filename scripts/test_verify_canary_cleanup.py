import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT_PATH = Path(__file__).with_name("verify_canary_cleanup.py")
SPEC = importlib.util.spec_from_file_location("verify_canary_cleanup", SCRIPT_PATH)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class VerifyCanaryCleanupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1_766_650_000

    def _clean_canaries(self) -> dict:
        return {
            "items": [
                {
                    "metadata": {"name": "web-saas-billing", "namespace": "web-saas-prod"},
                    "spec": {"targetRef": {"name": "web-saas-billing"}},
                    "status": {"phase": "Succeeded", "canaryWeight": 0},
                }
            ]
        }

    def _clean_deployments(self) -> dict:
        return {
            "items": [
                {
                    "metadata": {"name": "web-saas-billing", "namespace": "web-saas-prod"},
                    "spec": {"replicas": 0},
                    "status": {"readyReplicas": 0},
                }
            ]
        }

    def test_clean_dual_plane_passes(self) -> None:
        cloudrun = [
            # Active unrelated canary for a different service within TTL
            {
                "metadata": {
                    "name": "canary-accounts-11223344",
                    "labels": {
                        "managed-by": "canary-offloader",
                        "service-name": "accounts",
                        "release-sha": "11223344",
                        "ttl-expires-at": str(self.now + 600),
                    },
                }
            },
            # Unmanaged prod service must be ignored
            {
                "metadata": {
                    "name": "billing-svc-plus",
                    "labels": {},
                }
            },
        ]
        res = MOD.verify_cleanup(
            canaries_payload=self._clean_canaries(),
            deployments_payload=self._clean_deployments(),
            cloudrun_payload=cloudrun,
            released_service="billing",
            released_sha="deadbeef",
            now_epoch=self.now,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["findings"], [])
        self.assertEqual(res["checked"]["canaries"], 1)
        self.assertEqual(res["checked"]["target_deployments"], 1)
        self.assertEqual(res["checked"]["managed_cloudrun_services"], 1)

    def test_lingering_flagger_replicas_fails(self) -> None:
        deployments = {
            "items": [
                {
                    "metadata": {"name": "web-saas-billing", "namespace": "web-saas-prod"},
                    "spec": {"replicas": 1},
                    "status": {"readyReplicas": 1},
                }
            ]
        }
        res = MOD.verify_cleanup(
            canaries_payload=self._clean_canaries(),
            deployments_payload=deployments,
            now_epoch=self.now,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["findings"]), 1)
        self.assertEqual(res["findings"][0]["plane"], "k3s-flagger")
        self.assertIn("Deployment/web-saas-prod/web-saas-billing", res["findings"][0]["resource"])

    def test_nonzero_canary_weight_fails(self) -> None:
        canaries = {
            "items": [
                {
                    "metadata": {"name": "web-saas-console", "namespace": "web-saas-prod"},
                    "spec": {"targetRef": {"name": "web-saas-console"}},
                    "status": {"phase": "Progressing", "canaryWeight": 20},
                }
            ]
        }
        res = MOD.verify_cleanup(
            canaries_payload=canaries,
            deployments_payload={"items": []},
            now_epoch=self.now,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["findings"]), 2)

    def test_residual_cloudrun_for_released_sha_fails(self) -> None:
        cloudrun = [
            {
                "metadata": {
                    "name": "canary-billing-deadbeef",
                    "labels": {
                        "managed-by": "canary-offloader",
                        "service-name": "billing",
                        "release-sha": "deadbeef",
                        "ttl-expires-at": str(self.now + 1200),
                    },
                }
            }
        ]
        res = MOD.verify_cleanup(
            cloudrun_payload=cloudrun,
            released_service="billing",
            released_sha="deadbeef0123",
            now_epoch=self.now,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["findings"][0]["plane"], "cloud-run")
        self.assertIn("residual Cloud Run canary", res["findings"][0]["reason"])

    def test_expired_and_orphaned_cloudrun_detected(self) -> None:
        cloudrun = [
            {
                "metadata": {
                    "name": "canary-console-expired1",
                    "labels": {
                        "managed-by": "canary-offloader",
                        "ttl-expires-at": str(self.now - 10),
                    },
                }
            },
            {
                "metadata": {
                    "name": "canary-accounts-orphan1",
                    "creationTimestamp": "2025-12-25T00:00:00Z",
                    "labels": {
                        "managed-by": "canary-offloader",
                        "ttl-expires-at": "invalid",
                    },
                }
            },
        ]
        res = MOD.verify_cleanup(cloudrun_payload=cloudrun, now_epoch=self.now)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["findings"]), 2)

    def test_cli_writes_json_report_and_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            can_path = Path(tmp) / "canaries.json"
            dep_path = Path(tmp) / "deploys.json"
            out_path = Path(tmp) / "report.json"
            can_path.write_text(json.dumps(self._clean_canaries()), encoding="utf-8")
            dep_path.write_text(json.dumps(self._clean_deployments()), encoding="utf-8")
            rc = MOD.main([
                "--canaries-json", str(can_path),
                "--deployments-json", str(dep_path),
                "--now-epoch", str(self.now),
                "--json-out", str(out_path),
            ])
            self.assertEqual(rc, 0)
            saved = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertTrue(saved["ok"])


if __name__ == "__main__":
    unittest.main()
