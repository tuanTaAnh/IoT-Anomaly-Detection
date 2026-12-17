"""Activate a fixed Registry version in the local IoT Processor."""

import argparse
import fcntl
import json
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import joblib
import mlflow
from mlflow import MlflowClient

from training.config import ACTIVE, CHAMPION_ALIAS, COMPOSE_FILE, MODEL_NAME, ROOT, SERVICE, TRACKING_URI
from training.mlflow_tools.skab_registry import download_bundle
from windowing import SENSORS, WINDOW_SECONDS, WARMUP_SECONDS


def run(*command, capture=False, check=True):
    """Run a command from the repo root, optionally capturing stdout or allowing failure."""
    return subprocess.run(command, cwd=ROOT, check=check, stdout=subprocess.PIPE if capture else None,
                          text=True).stdout


def compose(*args, **kwargs):
    """Run Docker Compose against the configured project file."""
    return run("docker", "compose", "-f", str(COMPOSE_FILE), *args, **kwargs)


def inspect_container():
    """Return Docker metadata for the processor container, even if stopped."""
    container = compose("ps", "-aq", SERVICE, capture=True).strip()
    if not container:
        return None
    return json.loads(run("docker", "inspect", container, capture=True))[0]


def wait_loaded(image, provenance, timeout=60):
    """Wait for the expected image to report that it loaded the exact model provenance."""
    marker = "SKAB model loaded " + json.dumps(provenance, sort_keys=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        container = inspect_container()
        if container and container["Image"] == image:
            logs = run("docker", "logs", container["Id"], capture=True)
            if container["State"]["Running"] and marker in logs.splitlines():
                return
            if container["State"]["Status"] in {"exited", "dead"}:
                break
        time.sleep(1)
    raise RuntimeError(f"IoT Processor did not confirm that it loaded {provenance}.")


def activate(bundle, provenance):
    """Install a detector bundle and rebuild the processor, with rollback on failure."""
    config = json.loads(compose("config", "--format", "json", capture=True))
    image_tag = config["services"][SERVICE].get("image") or f"{config['name']}-{SERVICE}"
    previous = inspect_container()
    previous_image = (
        previous["Image"] if previous else
        run("docker", "image", "ls", "-q", "--no-trunc", image_tag, capture=True).strip()
    )
    previous_running = bool(previous and previous["State"]["Running"])

    # Stage beside the active bundle so replacement can be atomic.
    with TemporaryDirectory(dir=ACTIVE.parent) as work:
        backup = Path(work) / "previous.joblib"
        staged = Path(work) / "next.joblib"
        if ACTIVE.exists():
            shutil.copyfile(ACTIVE, backup)
        joblib.dump({**bundle, "provenance": provenance}, staged, compress=3)
        # Preserve the old image before Compose can replace its regular tag.
        recovery_tag = f"skab-processor-recovery:{uuid4().hex}" if previous_image else None
        if recovery_tag:
            run("docker", "tag", previous_image, recovery_tag)

        activating = False
        removable_recovery_tag = False
        try:
            staged.replace(ACTIVE)
            compose("build", SERVICE)
            image = run("docker", "image", "inspect", "--format", "{{.Id}}", image_tag, capture=True).strip()
            activating = True
            compose("up", "-d", "--no-deps", "--no-build", "--force-recreate", SERVICE)
            wait_loaded(image, provenance)
            removable_recovery_tag = True
        except (Exception, KeyboardInterrupt):
            if backup.exists():
                backup.replace(ACTIVE)
            else:
                ACTIVE.unlink(missing_ok=True)
            if recovery_tag:
                run("docker", "tag", recovery_tag, image_tag)
            # Recreate the old container only if activation reached container replacement.
            if activating and previous:
                compose("up", "-d", "--no-deps", "--no-build", "--force-recreate", SERVICE)
                if not previous_running:
                    compose("stop", SERVICE)
            elif activating:
                compose("rm", "--stop", "--force", SERVICE)
            removable_recovery_tag = True
            raise
        finally:
            # Keep the recovery tag if rollback itself failed.
            if recovery_tag and removable_recovery_tag:
                run("docker", "image", "rm", recovery_tag, check=False)


def deploy(version, alias, tracking_uri):
    """Resolve a Registry version or alias, verify its bundle, and activate it locally."""
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_registry_uri(tracking_uri)
    client = MlflowClient()
    registered = (client.get_model_version_by_alias(MODEL_NAME, alias) if alias
                  else client.get_model_version(MODEL_NAME, version))
    if registered.status != "READY" or not registered.run_id:
        raise ValueError("The registered detector must be ready and linked to its experiment run.")
    with TemporaryDirectory() as downloaded:
        bundle = download_bundle(registered.version, downloaded)
    source = bundle["source"]
    run_info = client.get_run(registered.run_id).data
    # Check that the bundle matches the logged experiment and the live feature contract.
    for field in ("evaluation_git_commit", "skab_revision", "baseline_sha256"):
        if not source.get(field) or source[field] != run_info.params.get(field):
            raise ValueError(f"Registry bundle and experiment run disagree on {field}.")
    if (str(bundle["consecutive"]) != run_info.params.get("consecutive_windows")
            or bundle["threshold"] != float(run_info.params["threshold"])
            or bundle["comparison_id"] != run_info.tags.get("comparison_id")
            or source["sensors"] != list(SENSORS)
            or source["window_seconds"] != WINDOW_SECONDS
            or source["warmup_seconds"] != WARMUP_SECONDS):
        raise ValueError("Registry bundle does not match the recorded detector configuration.")
    provenance = {
        "registered_model_name": MODEL_NAME,
        "registry_version": str(registered.version),
        "mlflow_run_id": registered.run_id,
        "evaluation_git_commit": source["evaluation_git_commit"],
        "evaluation_worktree_dirty": source["evaluation_worktree_dirty"],
        "skab_revision": source["skab_revision"],
    }
    ACTIVE.parent.mkdir(exist_ok=True)
    # Reject concurrent activations that would modify the same bundle and container.
    with ACTIVE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        activate(bundle, provenance)
    print(json.dumps(provenance, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--mode", choices=["ab", "production"])
    target.add_argument("--restore-experiment")
    target.add_argument("--version", type=int)
    target.add_argument("--alias", choices=[CHAMPION_ALIAS])
    parser.add_argument("--tracking-uri", default=TRACKING_URI)
    parser.add_argument("--champion-version", type=int)
    parser.add_argument("--challenger-version", type=int)
    parser.add_argument("--ratio", type=float, default=0.7)
    parser.add_argument("--seed", type=int, default=516)
    parser.add_argument("--interval", type=float, default=1)
    parser.add_argument("--fixture", choices=["streaming", "legacy"], default="streaming")
    parser.add_argument("--recording-id")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--start", action="store_true")
    args = parser.parse_args()
    from training.mlflow_tools.dual_deployment import ACTIVE_PAIR, deploy_pair, restore_pair

    ACTIVE.parent.mkdir(exist_ok=True)
    if args.mode or args.restore_experiment:
        with ACTIVE.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.restore_experiment:
                restore_pair(args.restore_experiment, compose)
            else:
                deploy_pair(args, compose)
    elif ACTIVE_PAIR.exists():
        parser.error("Use --mode production to replace an active dual deployment with a pinned pair.")
    else:
        deploy(args.version, args.alias, args.tracking_uri)
