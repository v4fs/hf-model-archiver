#!/usr/bin/env python3
"""Download Hugging Face model snapshots and archive them to S3 in the chosen storage class.

Layout in the bucket:
    s3://<bucket>/<org>/<model>/<commit-sha>/<files...>
    s3://<bucket>/<org>/<model>/<commit-sha>/_manifest.json   (STANDARD class, written last)

The manifest is the completion marker: models whose manifest already exists are skipped,
so the job is safe to re-run.
"""
import datetime as dt
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi, snapshot_download

WORK_DIR = Path("/var/lib/hf-archive")
MANIFEST = "_manifest.json"


def log(msg):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{now}] {msg}", flush=True)


def aws(*args, check=True, capture=False):
    return subprocess.run(["aws", *args], check=check, capture_output=capture, text=True)


def s3_object_exists(bucket, key):
    r = aws("s3api", "head-object", "--bucket", bucket, "--key", key, check=False, capture=True)
    return r.returncode == 0


def lfs_sha256(sibling):
    lfs = getattr(sibling, "lfs", None)
    if lfs is None:
        return None
    if isinstance(lfs, dict):
        return lfs.get("sha256")
    return getattr(lfs, "sha256", None)


def matches(path, patterns):
    if not patterns:
        return True
    return any(fnmatch.fnmatch(path, p + "*" if p.endswith("/") else p) for p in patterns)


def archive_model(api, cfg, model, token):
    repo_id = model["repo_id"]
    revision = model.get("revision") or "main"
    patterns = model.get("allow_patterns")
    bucket, storage_class = cfg["bucket"], cfg["storage_class"]

    info = api.model_info(repo_id, revision=revision, files_metadata=True)
    sha = info.sha
    tag = f"{repo_id}@{sha[:12]}"
    prefix = f"{repo_id}/{sha}"

    if s3_object_exists(bucket, f"{prefix}/{MANIFEST}"):
        log(f"{tag}: already archived, skipping")
        return

    siblings = {s.rfilename: s for s in (info.siblings or [])}
    expected = sum((s.size or 0) for name, s in siblings.items() if matches(name, patterns))
    free = shutil.disk_usage(WORK_DIR).free
    log(f"{tag}: ~{expected / 1e9:.2f} GB to download, {free / 1e9:.2f} GB free on disk")
    if expected > free:
        raise RuntimeError("not enough disk space; increase root_volume_gb")

    local = WORK_DIR / repo_id.replace("/", "__")
    if local.exists():
        shutil.rmtree(local)

    try:
        log(f"{tag}: downloading")
        snapshot_download(
            repo_id=repo_id,
            revision=sha,
            local_dir=str(local),
            allow_patterns=patterns,
            token=token,
        )

        files, total = [], 0
        for p in sorted(local.rglob("*")):
            rel = p.relative_to(local).as_posix()
            if not p.is_file() or rel.startswith(".cache/"):
                continue
            size = p.stat().st_size
            total += size
            s = siblings.get(rel)
            files.append({
                "path": rel,
                "size": size,
                "lfs_sha256": lfs_sha256(s) if s else None,
                "git_blob_id": getattr(s, "blob_id", None) if s else None,
            })
        if not files:
            raise RuntimeError("nothing was downloaded; check allow_patterns")

        log(f"{tag}: uploading {len(files)} files ({total / 1e9:.2f} GB) as {storage_class}")
        aws("s3", "sync", str(local), f"s3://{bucket}/{prefix}/",
            "--storage-class", storage_class,
            "--exclude", ".cache/*",
            "--only-show-errors")

        manifest = {
            "repo_id": repo_id,
            "requested_revision": revision,
            "commit_sha": sha,
            "archived_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "storage_class": storage_class,
            "allow_patterns": patterns,
            "total_bytes": total,
            "files": files,
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(manifest, fh, indent=2)
            manifest_path = fh.name
        aws("s3", "cp", manifest_path, f"s3://{bucket}/{prefix}/{MANIFEST}",
            "--storage-class", "STANDARD", "--content-type", "application/json",
            "--only-show-errors")
        os.unlink(manifest_path)
        log(f"{tag}: done -> s3://{bucket}/{prefix}/")
    finally:
        shutil.rmtree(local, ignore_errors=True)


def main():
    cfg = json.loads(Path(sys.argv[1]).read_text())
    os.environ.setdefault("AWS_DEFAULT_REGION", cfg["region"])
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("HF_TOKEN", "").strip()
    if not token or token == "None":
        log("HF_TOKEN is empty; create the SSM parameter (see README) and re-run")
        return 2

    api = HfApi(token=token)
    try:
        log(f"authenticated to Hugging Face as {api.whoami()['name']}")
    except Exception as e:
        log(f"Hugging Face rejected the token: {e}")
        return 2

    failed = []
    for model in cfg["models"]:
        try:
            archive_model(api, cfg, model, token)
        except Exception as e:  # keep going with the other models
            log(f"{model['repo_id']}: FAILED: {e}")
            failed.append(model["repo_id"])

    ok = len(cfg["models"]) - len(failed)
    log(f"finished: {ok} ok, {len(failed)} failed {failed if failed else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
