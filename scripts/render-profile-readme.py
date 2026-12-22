#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ORG = "shipyard-kit"
USER_AGENT = "shipyard-kit-homepage-generator"
REQUEST_TIMEOUT = 15
MAX_RETRIES = 3
MAX_TAG_PAGES = 20
OUTPUT = Path(__file__).resolve().parents[1] / "profile" / "README.md"

PACKAGE_MAP = {
    "accounts": {"title": "accounts", "description": "账户与身份相关镜像。"},
    "billing-service": {"title": "billing-service", "description": "计费服务镜像。"},
    "docs": {"title": "docs", "description": "文档站镜像。"},
    "console": {"title": "console", "description": "控制台前端镜像。"},
    "postgresql": {"title": "postgresql", "description": "PostgreSQL 基础镜像。"},
}

ENV_PACKAGE_GROUPS = {
    "sit": ["console"],
    "uat": ["accounts", "billing-service", "docs", "postgresql"],
    "prod": [],
}

ENV_PRIORITY = {
    "sit": [re.compile(r"^sit-"), re.compile(r"^snapshot-")],
    "uat": [re.compile(r"^uat-"), re.compile(r"^uat/")],
    "prod": [re.compile(r"^prod-"), re.compile(r"^prod/"), re.compile(r"^v\d")],
}

LINK_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')

_TOKEN_CACHE: dict[str, str] = {}
_TAGS_CACHE: dict[str, list[str]] = {}
_CREATED_CACHE: dict[tuple[str, str], str] = {}


def _urlopen_with_retry(req: urllib.request.Request) -> tuple[bytes, Any]:
    last_err: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                return resp.read(), resp.headers
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if isinstance(exc, urllib.error.HTTPError) and 400 <= exc.code < 500:
                raise
            if attempt < MAX_RETRIES:
                time.sleep(attempt)
    assert last_err is not None
    raise last_err


def _ghcr_token(package_name: str) -> str:
    if package_name in _TOKEN_CACHE:
        return _TOKEN_CACHE[package_name]
    scope = urllib.parse.quote(f"repository:{ORG}/{package_name}:pull", safe="")
    url = f"https://ghcr.io/token?service=ghcr.io&scope={scope}"
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    req = urllib.request.Request(url, headers=headers)
    raw, _ = _urlopen_with_retry(req)
    token = json.loads(raw.decode("utf-8")).get("token", "")
    if not token:
        raise RuntimeError(f"Empty GHCR pull token for {ORG}/{package_name}")
    _TOKEN_CACHE[package_name] = token
    return token


def _ghcr_get_json(package_name: str, url: str, accept: str) -> tuple[dict[str, Any], Any]:
    token = _ghcr_token(package_name)
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": accept,
            "User-Agent": USER_AGENT,
        },
    )
    raw, headers = _urlopen_with_retry(req)
    return json.loads(raw.decode("utf-8")), headers


def list_tags(package_name: str) -> list[str]:
    if package_name in _TAGS_CACHE:
        return _TAGS_CACHE[package_name]
    tags: list[str] = []
    next_url: str | None = f"https://ghcr.io/v2/{ORG}/{package_name}/tags/list?n=100"
    for _ in range(MAX_TAG_PAGES):
        if not next_url:
            break
        data, headers = _ghcr_get_json(package_name, next_url, "application/json")
        batch = data.get("tags") or []
        tags.extend(t for t in batch if isinstance(t, str))
        link = headers.get("Link") or headers.get("link") or ""
        m = LINK_NEXT.search(link)
        if m:
            candidate = m.group(1)
            next_url = urllib.parse.urljoin("https://ghcr.io", candidate)
        else:
            next_url = None
    _TAGS_CACHE[package_name] = tags
    return tags


def fetch_tag_created(package_name: str, tag: str) -> str:
    key = (package_name, tag)
    if key in _CREATED_CACHE:
        return _CREATED_CACHE[key]
    accept = ", ".join(
        [
            "application/vnd.oci.image.index.v1+json",
            "application/vnd.docker.distribution.manifest.list.v2+json",
            "application/vnd.oci.image.manifest.v1+json",
            "application/vnd.docker.distribution.manifest.v2+json",
        ]
    )
    created = ""
    try:
        manifest, _ = _ghcr_get_json(
            package_name,
            f"https://ghcr.io/v2/{ORG}/{package_name}/manifests/{urllib.parse.quote(tag, safe='')}",
            accept,
        )
        annotations = manifest.get("annotations") or {}
        created = annotations.get("org.opencontainers.image.created") or ""
        if not created and manifest.get("manifests"):
            sub = next(
                (
                    m
                    for m in manifest["manifests"]
                    if (m.get("platform") or {}).get("architecture") in {"amd64", "arm64"}
                ),
                manifest["manifests"][0],
            )
            sub_digest = sub.get("digest")
            if sub_digest:
                manifest, _ = _ghcr_get_json(
                    package_name,
                    f"https://ghcr.io/v2/{ORG}/{package_name}/manifests/{sub_digest}",
                    "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
                )
                created = (manifest.get("annotations") or {}).get("org.opencontainers.image.created") or ""
        if not created:
            cfg_digest = (manifest.get("config") or {}).get("digest")
            if cfg_digest:
                cfg, _ = _ghcr_get_json(
                    package_name,
                    f"https://ghcr.io/v2/{ORG}/{package_name}/blobs/{cfg_digest}",
                    "application/json",
                )
                created = cfg.get("created") or ""
                if not created:
                    labels = (cfg.get("config") or {}).get("Labels") or {}
                    created = labels.get("org.opencontainers.image.created") or ""
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, json.JSONDecodeError, ValueError):
        created = ""
    _CREATED_CACHE[key] = created
    return created


def _tag_sort_key(tag: str) -> tuple[str, str]:
    """Extract embedded date/semver-like ordering hint when created timestamps are equal or absent."""
    m = re.search(r"(20\d{2}\.\d{2}\.\d{2})(?:-r(\d+))?", tag)
    if m:
        rev = f"{int(m.group(2)):06d}" if m.group(2) else "000000"
        return (f"{m.group(1)}-r{rev}", tag)
    return ("", tag)


def _select_candidate_tags(tags: list[str], env: str) -> list[str]:
    patterns = ENV_PRIORITY[env]
    matched = [t for t in tags if any(p.match(t) for p in patterns)]
    if matched:
        matched.sort(key=_tag_sort_key, reverse=True)
        return matched
    if env == "uat" and "latest" in tags:
        return ["latest"]
    if env == "sit":
        sha_tags = [t for t in tags if t.startswith("sha-")]
        if sha_tags:
            return sha_tags[-5:]
        if "latest" in tags:
            return ["latest"]
    return []


def env_version_for_package(package_name: str, env: str) -> dict[str, Any] | None:
    tags = list_tags(package_name)
    candidates = _select_candidate_tags(tags, env)
    if not candidates:
        return None
    # Inspect up to 5 newest candidates by tag sort order to pick the true latest by image created_at.
    sample = candidates[:5]
    best_tag = sample[0]
    best_created = ""
    for tag in sample:
        created = fetch_tag_created(package_name, tag)
        if created > best_created:
            best_created = created
            best_tag = tag
    picked_tags = [best_tag]
    if best_tag != "latest" and "latest" in tags and env == "uat":
        # Only display "latest" alongside named tag if pointing to same flow (best-effort)
        pass
    return {
        "created_at": best_created,
        "metadata": {"container": {"tags": picked_tags}},
    }


def short_tag(tag: str) -> str:
    if tag.startswith("sha-"):
        return tag[4:11]
    if len(tag) > 40:
        return tag[:20] + "…" + tag[-19:]
    return tag


def format_tags(version: dict[str, Any] | None) -> str:
    """At most 2 tags; drop sha- tags when a human-readable tag exists."""
    if not version:
        return "—"
    tags = version.get("metadata", {}).get("container", {}).get("tags", []) or []
    named = [t for t in tags if not t.startswith("sha-") and t != "latest"]
    picked = named[:1] or [t for t in tags if t.startswith("sha-")][:1]
    if "latest" in tags:
        picked.append("latest")
    return " · ".join(f"`{short_tag(t)}`" for t in picked[:2]) if picked else "—"


def updated_at(version: dict[str, Any] | None) -> str:
    if not version or not version.get("created_at"):
        return "—"
    return version["created_at"].replace("T", " ")[:16]


TEXT = {
    "en": {
        "comment": "generated by CI, do not edit by hand",
        "header": "| Env | Purpose | Status | Latest | Updated (UTC) |",
        "purpose": {"prod": "Production", "uat": "Pre-release", "sit": "Integration"},
        "none": "no_release",
        "summary": "Image tags",
        "img_header": "| Env | Image | Tag |",
    },
    "zh": {
        "comment": "CI 生成，请勿手改",
        "header": "| 环境 | 定位 | 状态 | 最新版本 | 更新时间 (UTC) |",
        "purpose": {"prod": "生产发布", "uat": "预发验证", "sit": "验证集成"},
        "none": "暂无发布",
        "summary": "镜像清单 (Image Tags)",
        "img_header": "| 环境 | 镜像 | Tag |",
    },
}

ENV_LEAD_PACKAGE = {"prod": "postgresql", "uat": "billing-service", "sit": "console"}

TARGETS = {
    "en": OUTPUT,
    "zh": OUTPUT.with_name("README_ZH.md"),
}

BLOCK = re.compile(r"<!-- RELEASES:START.*?<!-- RELEASES:END -->", re.S)


def status_badge(version: dict[str, Any] | None, lang: str) -> str:
    if version:
        return "![artifact found](https://img.shields.io/badge/-artifact_found-2F855A)"
    return f"![none](https://img.shields.io/badge/-{TEXT[lang]['none']}-lightgrey)"


def collect() -> dict[str, Any]:
    latest = {env: env_version_for_package(ENV_LEAD_PACKAGE[env], env) for env in ("prod", "uat", "sit")}
    images = []
    for env in ("sit", "uat", "prod"):
        for package_name in ENV_PACKAGE_GROUPS[env]:
            images.append((env, PACKAGE_MAP[package_name]["title"], env_version_for_package(package_name, env)))
    return {"latest": latest, "images": images}


def render_block(data: dict[str, Any], lang: str) -> str:
    t = TEXT[lang]
    lines = [f"<!-- RELEASES:START — {t['comment']} -->", t["header"], "| :--- | :--- | :--- | :--- | :--- |"]
    for env in ("prod", "uat", "sit"):
        version = data["latest"][env]
        lines.append(
            f"| `{env}` | {t['purpose'][env]} | {status_badge(version, lang)} | {format_tags(version)} | {updated_at(version)} |"
        )
    lines += ["", "<details>", f"<summary>{t['summary']}</summary>", "", t["img_header"], "| :--- | :--- | :--- |"]
    for env, title, version in data["images"]:
        lines.append(f"| {env} | {title} | {format_tags(version)} |")
    lines += ["", "</details>", "<!-- RELEASES:END -->"]
    return "\n".join(lines)


def main() -> int:
    # GITHUB_TOKEN is optional because GHCR anonymous pull tokens work for public packages.
    _ = os.environ.get("GITHUB_TOKEN", "")
    data = collect()
    for lang, path in TARGETS.items():
        text = path.read_text(encoding="utf-8")
        if not BLOCK.search(text):
            raise SystemExit(f"RELEASES markers missing in {path}")
        path.write_text(BLOCK.sub(lambda _: render_block(data, lang), text), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
