#!/usr/bin/env python3
"""Download Hugging Face model snapshots and archive them to S3 in the chosen storage class.

Layout in the bucket:
    s3://<bucket>/<org>/<model>/<commit-sha>/<files...>
    s3://<bucket>/<org>/<model>/<commit-sha>/_manifest.json   (STANDARD class, written last)

The manifest is the completion marker and lists every archived file. Files already listed
are skipped, so the job is safe to re-run, and a re-run with more files (e.g. another GGUF
quantization of the same commit) adds only those and rewrites the manifest.
"""
import contextlib
import datetime as dt
import fnmatch
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from huggingface_hub import HfApi, snapshot_download

WORK_DIR = Path("/var/lib/hf-archive")
MANIFEST = "_manifest.json"
PROGRESS_SECONDS = 120


def log(msg):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{now}] {msg}", flush=True)


def aws(*args, check=True, capture=False):
    return subprocess.run(["aws", *args], check=check, capture_output=capture, text=True)


def read_manifest(s3, bucket, key):
    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
    except s3.exceptions.NoSuchKey:
        return None, None
    with contextlib.closing(obj["Body"]) as body:
        manifest = json.load(body)
    for entry in manifest["files"]:
        entry.setdefault("storage_class", manifest["storage_class"])
    return manifest, obj["ETag"]


def publish_manifest(s3, bucket, key, old, etag, update):
    """Merge with the current manifest again if another worker publishes first."""
    while True:
        files = {f["path"]: f for f in old["files"]} if old else {}
        for entry in update["files"]:
            path = entry["path"]
            if path in files and files[path]["storage_class"] != entry["storage_class"]:
                # Overlapping uploads may have finished in a different order.
                head = s3.head_object(Bucket=bucket, Key=key.rsplit("/", 1)[0] + "/" + path)
                entry = dict(entry, storage_class=head.get("StorageClass", "STANDARD"))
            files[path] = entry
        merged = sorted(files.values(), key=lambda f: f["path"])
        classes = {f["storage_class"] for f in merged}
        patterns = update["allow_patterns"]
        if old:
            patterns = (sorted(set(old["allow_patterns"]) | set(patterns))
                        if old["allow_patterns"] and patterns else None)
        manifest = dict(update, files=merged, allow_patterns=patterns,
                        storage_class=classes.pop() if len(classes) == 1 else "MIXED",
                        total_bytes=sum(f["size"] for f in merged))
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(manifest, indent=2).encode(),
                          ContentType="application/json", **condition)
            return
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("PreconditionFailed", "ConditionalRequestConflict"):
                raise
            old, etag = read_manifest(s3, bucket, key)


def dir_bytes(path):
    total = 0
    for p in path.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:  # renamed or removed while we looked
            pass
    return total


def hours_str(seconds):
    return f"{seconds / 60:.0f} min" if seconds < 5400 else f"{seconds / 3600:.1f} h"


@contextlib.contextmanager
def progress(tag, verb, total, measure=None):
    """Log a progress line every PROGRESS_SECONDS while a long step runs."""
    stop, start = threading.Event(), time.time()

    def loop():
        while not stop.wait(PROGRESS_SECONDS):
            elapsed = time.time() - start
            if measure is None:
                log(f"{tag}: still {verb} ({hours_str(elapsed)} so far)")
                continue
            done = min(measure(), total)
            rate = done / elapsed
            left = f", about {hours_str((total - done) / rate)} left" if rate > 0 else ""
            log(f"{tag}: {verb} {done / 1e9:.1f} of {total / 1e9:.1f} GB ({rate / 1e6:.0f} MB/s{left})")

    threading.Thread(target=loop, daemon=True).start()
    try:
        yield
    finally:
        stop.set()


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

    siblings = {s.rfilename: s for s in (info.siblings or [])}
    wanted = [name for name in siblings if matches(name, patterns)]
    if not wanted:
        raise RuntimeError("no files match allow_patterns")

    if MANIFEST in wanted:
        raise RuntimeError(f"{MANIFEST} is reserved for archive metadata")
    s3 = boto3.client("s3", region_name=cfg["region"])
    key = f"{prefix}/{MANIFEST}"
    old, etag = read_manifest(s3, bucket, key)
    have = {f["path"] for f in old["files"]} if old else set()
    missing = [name for name in wanted if name not in have]
    if not missing:
        log(f"{tag}: already archived, skipping")
        return prefix
    if have:
        log(f"{tag}: {len(have)} files already archived, adding {len(missing)}")
        download_patterns = [glob.escape(name) for name in missing]
    else:
        download_patterns = patterns

    expected = sum((siblings[name].size or 0) for name in missing)
    free = shutil.disk_usage(WORK_DIR).free
    log(f"{tag}: ~{expected / 1e9:.2f} GB to download, {free / 1e9:.2f} GB free on disk")
    if expected > free:
        raise RuntimeError("not enough disk space; increase root_volume_gb")

    local = WORK_DIR / repo_id.replace("/", "__")
    if local.exists():
        shutil.rmtree(local)

    try:
        log(f"{tag}: downloading")
        with progress(tag, "downloaded", expected, lambda: dir_bytes(local)):
            snapshot_download(
                repo_id=repo_id,
                revision=sha,
                local_dir=str(local),
                allow_patterns=download_patterns,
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
                "storage_class": storage_class,
            })
        if not files:
            raise RuntimeError("nothing was downloaded; check allow_patterns")

        log(f"{tag}: uploading {len(files)} files ({total / 1e9:.2f} GB) as {storage_class}")
        with progress(tag, "uploading", total):  # plus one "upload:" line per finished file
            aws("s3", "sync", str(local), f"s3://{bucket}/{prefix}/",
                "--storage-class", storage_class,
                "--exclude", ".cache/*",
                "--no-progress")

        publish_manifest(s3, bucket, key, old, etag, {
            "repo_id": repo_id,
            "requested_revision": revision,
            "commit_sha": sha,
            "archived_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "allow_patterns": patterns,
            "files": files,
        })
        log(f"{tag}: done -> s3://{bucket}/{prefix}/")
        return prefix
    finally:
        shutil.rmtree(local, ignore_errors=True)


def write_result(cfg, results):
    """Per-model outcome for ./archive, which reads it instead of guessing from the bucket."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump({"models": results}, fh, indent=2)
        path = fh.name
    aws("s3", "cp", path, f"s3://{cfg['bucket']}/{cfg['result_key']}",
        "--content-type", "application/json", "--only-show-errors")
    os.unlink(path)


def run(cfg):
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token or token == "None":
        return "could not read the Hugging Face token from SSM"
    api = HfApi(token=token)
    try:
        log(f"authenticated to Hugging Face as {api.whoami()['name']}")
    except Exception as e:
        return f"Hugging Face rejected the token: {e}"

    results = []
    for model in cfg["models"]:
        try:
            prefix = archive_model(api, cfg, model, token)
            results.append({"repo_id": model["repo_id"], "ok": True, "prefix": prefix})
        except Exception as e:  # keep going with the other models
            log(f"{model['repo_id']}: FAILED: {e}")
            results.append({"repo_id": model["repo_id"], "ok": False, "error": str(e)})
    return results


def main():
    cfg = json.loads(Path(sys.argv[1]).read_text())
    os.environ.setdefault("AWS_DEFAULT_REGION", cfg["region"])
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    results = run(cfg)
    if isinstance(results, str):  # failed before any model: every model gets that error
        log(results)
        results = [{"repo_id": m["repo_id"], "ok": False, "error": results} for m in cfg["models"]]
    write_result(cfg, results)
    failed = [r["repo_id"] for r in results if not r["ok"]]
    log(f"finished: {len(results) - len(failed)} ok, {len(failed)} failed {failed if failed else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
