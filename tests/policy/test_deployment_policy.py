"""Deployment policy tests (requirement I3, discussion 012 S3).

Trivy checks the Dockerfiles (and, later, Terraform) for misconfigurations, but it does not read
Docker Compose files. These tests hold the rules we rely on for the Compose stack and the images,
so a change that breaks one fails CI with the reason.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = sorted((ROOT / "deploy" / "compose").glob("docker-compose*.yml"))
DOCKERFILES = sorted([ROOT / "gateway" / "Dockerfile", *(ROOT / "services").glob("*/Dockerfile")])

# The only container allowed to run as root, and why (ADR-0029).
ROOT_ALLOWED = {"otel-collector": "reads Docker's log files from a read-only host mount"}
# Credential-looking settings that are deliberately literal, and why.
LITERAL_ALLOWED = {"MOCK_PROVIDER_API_KEY": "a fake key that only the mock provider accepts"}
SECRET_NAME = re.compile(r"PASSWORD|TOKEN|SECRET|SIGNING_KEY|API_KEY")
GATEWAY_METRICS_PORT = "9464"


class ComposeLoader(yaml.SafeLoader):
    """Reads Compose's merge tags: `!reset` clears a value from the main file; `!override`
    replaces it."""


def _tagged(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return loader.construct_scalar(node)  # type: ignore[arg-type]


ComposeLoader.add_constructor("!reset", _tagged)
ComposeLoader.add_constructor("!override", _tagged)


def load(path: Path) -> dict[str, Any]:
    return yaml.load(path.read_text(), Loader=ComposeLoader) or {}  # noqa: S506 - safe loader subclass


def services() -> list[tuple[str, str, dict[str, Any]]]:
    found = []
    for path in COMPOSE_FILES:
        doc = load(path)
        for name, spec in (doc.get("services") or {}).items():
            found.append((path.name, name, spec or {}))
    return found


def environment(spec: dict[str, Any]) -> dict[str, str]:
    env = spec.get("environment") or {}
    if isinstance(env, list):  # the "KEY=value" list form
        return dict(item.split("=", 1) if "=" in item else (item, "") for item in env)
    return {key: "" if value is None else str(value) for key, value in env.items()}


def test_the_files_under_policy_exist() -> None:
    assert len(COMPOSE_FILES) >= 3, COMPOSE_FILES
    assert len(DOCKERFILES) == 4, DOCKERFILES
    assert len(services()) >= 10


def test_every_image_names_an_explicit_version() -> None:
    """No `latest` and no floating names: a version tag, or a digest for images without versions."""
    images = [(f"{f}:{name}", spec["image"]) for f, name, spec in services() if "image" in spec]
    for dockerfile in DOCKERFILES:
        for line in dockerfile.read_text().splitlines():
            if line.upper().startswith("FROM "):
                images.append((dockerfile.relative_to(ROOT).as_posix(), line.split()[1]))
    assert images
    for where, image in images:
        if re.search(r"@sha256:[0-9a-f]{64}$", image):
            continue
        # Our own images in the cloud: the tag is the release's commit SHA, required at deploy time.
        if re.fullmatch(
            r"\$\{ACT_IMAGE_REGISTRY:\?[^}]+\}/act-[a-z-]+:\$\{ACT_IMAGE_TAG:\?[^}]+\}", image
        ):
            continue
        tag = image.rsplit(":", 1)
        assert len(tag) == 2 and re.search(r"\d", tag[1]) and "latest" not in tag[1], (
            f"{where}: image {image!r} has no explicit version tag"
        )


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.parent.name)
def test_our_images_run_as_a_non_root_user(dockerfile: Path) -> None:
    final_stage = dockerfile.read_text().split("\nFROM ")[-1]
    users = [line.split()[1] for line in final_stage.splitlines() if line.startswith("USER ")]
    assert users, f"{dockerfile}: the final stage sets no USER, so it runs as root"
    assert users[-1].split(":")[0] not in {"root", "0"}, f"{dockerfile}: runs as root"


def test_only_the_documented_container_runs_as_root() -> None:
    for file, name, spec in services():
        user = str(spec.get("user", "")).split(":")[0]
        if user in {"0", "root"}:
            assert name in ROOT_ALLOWED, f"{file}: service {name!r} runs as root"


def test_secrets_come_from_variables_never_literals() -> None:
    """Credentials are injected from the environment (`make dev-secrets`, SSM in the cloud)."""
    for file, name, spec in services():
        for key, value in environment(spec).items():
            if not SECRET_NAME.search(key) or key in LITERAL_ALLOWED:
                continue
            assert value.startswith("${") or "${" in value, (
                f"{file}: {name}.{key} is a literal; take it from a variable"
            )


def test_gateway_metrics_port_is_never_published() -> None:
    """Consumers must not reach operational metrics (011 O3)."""
    for file, name, spec in services():
        for port in spec.get("ports") or []:
            published = str(port.get("target", "") if isinstance(port, dict) else port)
            assert GATEWAY_METRICS_PORT not in published.split(":"), (
                f"{file}: {name} publishes the metrics port"
            )


def test_in_the_cloud_only_caddy_is_public() -> None:
    """Caddy is the only public listener (ADR-0013); the Control Tower API stays internal
    (ADR-0010)."""
    main = load(COMPOSE_FILES[0].parent / "docker-compose.yml")["services"]
    cloud = load(COMPOSE_FILES[0].parent / "docker-compose.cloud.yml")["services"]
    published = {
        name
        for name, spec in main.items()
        if (cloud.get(name, {}).get("ports", spec.get("ports")) or [])
    } | {name for name, spec in cloud.items() if name not in main and spec.get("ports")}
    assert published == {"caddy"}, published
    assert sorted(cloud["caddy"]["ports"]) == ["443:443", "80:80"]


def test_cloud_services_use_the_released_images() -> None:
    cloud = load(COMPOSE_FILES[0].parent / "docker-compose.cloud.yml")["services"]
    for name in ("gateway", "control-tower", "ui", "mock-provider"):
        assert f"/act-{name}:${{ACT_IMAGE_TAG:?" in cloud[name]["image"], name
