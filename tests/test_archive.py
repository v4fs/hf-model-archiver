import hashlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import boto3
from botocore.exceptions import ClientError
from botocore.stub import ANY, Stubber

ROOT = Path(__file__).resolve().parents[1]
cli = runpy.run_path(str(ROOT / "archive"))
worker = runpy.run_path(str(ROOT / "scripts/archive.py"))


class JobTests(unittest.TestCase):
    def test_bad_output_stops_before_planning(self):
        apply = cli["apply_jobs"]
        for stdout in ("", "bad json"):
            with tempfile.TemporaryDirectory() as tmp, patch.dict(
                apply.__globals__, LOG_DIR=Path(tmp), run=Mock(return_value=Mock(stdout=stdout)), terraform=Mock()
            ) as env:
                with self.assertRaises(cli["CommandFailed"]):
                    apply({}, lambda jobs: jobs.clear(), "cleanup")
                env["terraform"].assert_not_called()

    def test_concurrent_change_rejects_plan(self):
        plan = {"output_changes": {"jobs": {"before": {"new": {}}}}}
        with self.assertRaisesRegex(cli["CommandFailed"], "Another checkout"):
            cli["check_job_plan"](plan, {}, {})

    def test_only_requested_worker_can_be_removed(self):
        previous = {"one": {}, "two": {}}
        resource = {"type": "aws_instance", "address": "worker", "change": {"actions": ["delete"]}}
        plan = {"output_changes": {"jobs": {"before": previous}}, "resource_changes": [resource]}
        for index in ("one", 0):
            resource["index"] = index
            with self.assertRaisesRegex(cli["CommandFailed"], "Unexpected removal"):
                cli["check_job_plan"](plan, previous, {"one": {}})
        resource["index"] = "two"
        cli["check_job_plan"](plan, previous, {"one": {}})


class DownloadTests(unittest.TestCase):
    def test_same_size_wrong_revision(self):
        entry = {"size": 4, "lfs_sha256": hashlib.sha256(b"good").hexdigest()}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config"
            path.write_bytes(b"oops")
            self.assertFalse(cli["file_ok"](path, entry))
            path.write_bytes(b"good")
            self.assertTrue(cli["file_ok"](path, entry))

    def test_list_reads_only_commit_marker_and_normalizes_old_entries(self):
        prefix = "org/model/" + "a" * 40 + "/"
        folders = {"": ["_logs/", "org/"], "org/": ["org/model/"], "org/model/": [prefix]}
        aws = Mock(side_effect=lambda *args: folders[args[args.index("--prefix") + 1]])
        aws.get_bytes.return_value = json.dumps({"repo_id": "org/model", "archived_at": "today",
                                                 "storage_class": "GLACIER", "files": [{"path": "x"}]})
        manifest, = cli["load_archive"](aws, "bucket")
        aws.get_bytes.assert_called_once_with("bucket", prefix + "_manifest.json")
        self.assertEqual(manifest["files"][0]["storage_class"], "GLACIER")


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.s3 = boto3.client("s3", region_name="us-east-1", aws_access_key_id="test",
                               aws_secret_access_key="test")
        self.stub = Stubber(self.s3)
        self.stub.activate()
        self.addCleanup(self.stub.deactivate)

    def test_only_missing_key_means_new_archive(self):
        for code, status in (("NoSuchKey", 404), ("AccessDenied", 403)):
            self.stub.add_client_error("get_object", code, http_status_code=status)
        read = worker["read_manifest"]
        self.assertEqual(read(self.s3, "bucket", "key"), (None, None))
        with self.assertRaises(ClientError):
            read(self.s3, "bucket", "key")
        self.stub.add_response("get_object", {"Body": io.BytesIO(b"bad json"), "ETag": '"etag"'})
        with self.assertRaises(ValueError):
            read(self.s3, "bucket", "key")

    def test_racing_create_merges_legacy_manifest(self):
        args = {"Bucket": "bucket", "Key": "key"}
        put = dict(args, ContentType="application/json", Body=ANY)
        self.stub.add_client_error("put_object", "PreconditionFailed", http_status_code=412,
                                   expected_params=dict(put, IfNoneMatch="*"))
        old = {"storage_class": "GLACIER", "allow_patterns": ["a"], "files": [{"path": "a", "size": 1}]}
        self.stub.add_response("get_object", {"ETag": '"etag"', "Body": io.BytesIO(json.dumps(old).encode())}, args)
        self.stub.add_response("put_object", {}, dict(put, IfMatch='"etag"'))
        update = {"allow_patterns": ["b"], "files": [{"path": "b", "size": 2, "storage_class": "STANDARD"}]}
        with patch.object(self.s3, "put_object", wraps=self.s3.put_object) as write:
            worker["publish_manifest"](self.s3, "bucket", "key", None, None, update)
        result = json.loads(write.call_args.kwargs["Body"])
        self.assertEqual([f["path"] for f in result["files"]], ["a", "b"])
        self.assertEqual(result["storage_class"], "MIXED")
        self.assertEqual(result["total_bytes"], 3)
        self.stub.assert_no_pending_responses()
