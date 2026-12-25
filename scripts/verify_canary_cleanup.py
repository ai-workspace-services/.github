#!/usr/bin/env python3
"""Dual-plane post-success canary cleanup verifier (pure Python stdlib).

Validates that after a release succeeds, zero leftover canary replicas or
ephemeral Cloud Run canary services remain:
  1. K3s / Flagger plane:
     - Each Flagger Canary has status.phase == "Succeeded" and status.canaryWeight == 0
     - Each canary target Deployment (metadata.name == spec.targetRef.name) has
       spec.replicas == 0 and status.readyReplicas == 0
  2. Cloud Run plane:
     - Zero managed `canary-*` services (label `managed-by=canary-offloader`) remain
       matching the released service/SHA (when --released-service / --released-sha given)
     - Flags any expired or orphaned managed `canary-*` services past `ttl-expires-at`
       or creation timestamp + hard_ceiling_minutes (default 90m)

All inputs are local JSON fixtures or snapshots exported from kubectl/gcloud.
Exits 0 only when both planes pass cleanly; exits 1 otherwise.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Optional, Sequence

REQUIRED_MANAGED_BY_KEY = "managed-by"
REQUIRED_MANAGED_BY_VALUE = "canary-offloader"
REQUIRED_SERVICE_PREFIX = "canary-"
TTL_EXPIRES_AT_KEY = "ttl-expires-at"
DEFAULT_HARD_CEILING_MINUTES = 90

_DIGITS_RE = re.compile(r"^[0-9]+$")
_ISO_FRAC_RE = re.compile(r"(\.[0-9]+)")


def _parse_rfc3339_epoch(raw: Any) -> Optional[int]:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    match = _ISO_FRAC_RE.search(text)
    if match and len(match.group(1)) > 7:
        text = text[: match.start(1)] + match.group(1)[:7] + text[match.end(1) :]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.astimezone(timezone.utc).timestamp())


def _extract_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return [item for item in payload["items"] if isinstance(item, dict)]
    return []


def _load_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _matches_released(name: str, labels: dict[str, Any], released_service: str, released_sha: str) -> bool:
    svc = released_service.strip().lower()
    sha = re.sub(r"[^a-z0-9]", "", released_sha.strip().lower())
    if not svc and not sha:
        return False

    lower_name = name.lower()
    label_svc = str(labels.get("service-name") or "").strip().lower()
    label_sha = re.sub(r"[^a-z0-9]", "", str(labels.get("release-sha") or "").strip().lower())

    svc_ok = True
    if svc:
        svc_ok = label_svc == svc or lower_name.startswith(f"canary-{svc}-") or lower_name == f"canary-{svc}"
    sha_ok = True
    if sha:
        short_sha = sha[:8]
        sha_ok = (
            (bool(label_sha) and (label_sha.startswith(short_sha) or sha.startswith(label_sha)))
            or lower_name.endswith(f"-{short_sha}")
            or lower_name.endswith(f"-{sha[-10:]}")
            or (len(sha) >= 6 and sha in lower_name)
        )
    return svc_ok and sha_ok


def verify_cleanup(
    *,
    canaries_payload: Any = None,
    deployments_payload: Any = None,
    cloudrun_payload: Any = None,
    released_service: str = "",
    released_sha: str = "",
    hard_ceiling_minutes: int = DEFAULT_HARD_CEILING_MINUTES,
    now_epoch: Optional[int] = None,
) -> dict[str, Any]:
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    hard_ceiling_s = max(1, int(hard_ceiling_minutes)) * 60

    findings: list[dict[str, str]] = []
    checked_canaries = 0
    checked_deployments = 0
    checked_cloudrun = 0

    deployments_by_name: dict[str, dict[str, Any]] = {}
    for dep in _extract_items(deployments_payload):
        meta = dep.get("metadata") or {}
        name = str(meta.get("name") or "").strip()
        if name:
            deployments_by_name[name] = dep

    # 1. K3s / Flagger plane checks.
    for canary in _extract_items(canaries_payload):
        meta = canary.get("metadata") or {}
        spec = canary.get("spec") or {}
        status = canary.get("status") or {}
        canary_name = str(meta.get("name") or "<unnamed>")
        ns = str(meta.get("namespace") or "")
        label = f"{ns}/{canary_name}" if ns else canary_name
        checked_canaries += 1

        phase = str(status.get("phase") or "")
        weight = status.get("canaryWeight")
        weight_num = int(weight) if isinstance(weight, (int, float)) else 0

        if phase != "Succeeded":
            findings.append({
                "plane": "k3s-flagger",
                "resource": f"Canary/{label}",
                "reason": f"phase is {phase!r}, expected 'Succeeded'",
            })
        if weight is None or weight_num != 0:
            findings.append({
                "plane": "k3s-flagger",
                "resource": f"Canary/{label}",
                "reason": f"canaryWeight is {weight!r}, expected 0",
            })

        target_ref = spec.get("targetRef") or {}
        target_name = str(target_ref.get("name") or "").strip()
        if target_name and target_name in deployments_by_name:
            checked_deployments += 1
            dep = deployments_by_name[target_name]
            dep_spec = dep.get("spec") or {}
            dep_status = dep.get("status") or {}
            spec_replicas = int(dep_spec.get("replicas") or 0)
            ready_replicas = int(dep_status.get("readyReplicas") or 0)
            if spec_replicas != 0 or ready_replicas != 0:
                dep_ns = str((dep.get("metadata") or {}).get("namespace") or ns)
                dep_label = f"{dep_ns}/{target_name}" if dep_ns else target_name
                findings.append({
                    "plane": "k3s-flagger",
                    "resource": f"Deployment/{dep_label}",
                    "reason": f"residual canary target replicas: spec.replicas={spec_replicas}, status.readyReplicas={ready_replicas}",
                })

    # 2. Cloud Run plane checks.
    for svc in _extract_items(cloudrun_payload):
        meta = svc.get("metadata") or {}
        name = str(meta.get("name") or "").strip()
        labels = meta.get("labels") or {}
        if not name.startswith(REQUIRED_SERVICE_PREFIX):
            continue
        if labels.get(REQUIRED_MANAGED_BY_KEY) != REQUIRED_MANAGED_BY_VALUE:
            continue
        checked_cloudrun += 1

        if _matches_released(name, labels, released_service, released_sha):
            findings.append({
                "plane": "cloud-run",
                "resource": f"Service/{name}",
                "reason": f"residual Cloud Run canary for released service={released_service or '*'} sha={released_sha or '*'}",
            })
            continue

        expires_raw = str(labels.get(TTL_EXPIRES_AT_KEY) or "").strip()
        if _DIGITS_RE.match(expires_raw):
            expires_epoch = int(expires_raw)
            if now >= expires_epoch:
                findings.append({
                    "plane": "cloud-run",
                    "resource": f"Service/{name}",
                    "reason": f"expired managed canary (ttl-expires-at={expires_epoch} <= now={now})",
                })
        else:
            created_epoch = _parse_rfc3339_epoch(meta.get("creationTimestamp") or meta.get("createTime"))
            if created_epoch is not None and created_epoch + hard_ceiling_s < now:
                findings.append({
                    "plane": "cloud-run",
                    "resource": f"Service/{name}",
                    "reason": f"orphaned managed canary missing valid ttl-expires-at past {hard_ceiling_minutes}m hard ceiling",
                })

    return {
        "ok": len(findings) == 0,
        "checked": {
            "canaries": checked_canaries,
            "target_deployments": checked_deployments,
            "managed_cloudrun_services": checked_cloudrun,
        },
        "released_service": released_service,
        "released_sha": released_sha,
        "now_epoch": now,
        "findings": findings,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify dual-plane post-success canary cleanup.")
    parser.add_argument("--canaries-json", default="", help="Path to `kubectl get canary -o json` output")
    parser.add_argument("--deployments-json", default="", help="Path to `kubectl get deploy -o json` output")
    parser.add_argument("--cloudrun-services-json", default="", help="Path to `gcloud run services list --format=json` output")
    parser.add_argument("--released-service", default="", help="Service name just released (e.g. billing-service, console)")
    parser.add_argument("--released-sha", default="", help="Short or full commit SHA just released")
    parser.add_argument("--hard-ceiling-minutes", type=int, default=DEFAULT_HARD_CEILING_MINUTES)
    parser.add_argument("--now-epoch", type=int, default=None)
    parser.add_argument("--json-out", default="", help="Optional path to write structured JSON report")
    args = parser.parse_args(argv)

    result = verify_cleanup(
        canaries_payload=_load_json(args.canaries_json) if args.canaries_json else None,
        deployments_payload=_load_json(args.deployments_json) if args.deployments_json else None,
        cloudrun_payload=_load_json(args.cloudrun_services_json) if args.cloudrun_services_json else None,
        released_service=args.released_service,
        released_sha=args.released_sha,
        hard_ceiling_minutes=args.hard_ceiling_minutes,
        now_epoch=args.now_epoch,
    )

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if result["ok"]:
        print(
            f"OK: dual-plane canary cleanup verified "
            f"(canaries={result['checked']['canaries']}, "
            f"target_deployments={result['checked']['target_deployments']}, "
            f"managed_cloudrun={result['checked']['managed_cloudrun_services']})"
        )
        return 0

    print(f"FAIL: {len(result['findings'])} lingering canary cleanup finding(s):")
    for item in result["findings"]:
        print(f"  - [{item['plane']}] {item['resource']}: {item['reason']}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
