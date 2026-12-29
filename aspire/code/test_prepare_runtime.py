"""Focused operational-bridge tests: no subprocess or cluster is started."""
import hashlib
import json
import os
import pathlib
import types
import unittest
from unittest import mock

import prepare_runtime


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(os.environ["ASPIRE_CHECK_ROOT"]) / self.id().split(".")[-1]
        (self.root / "code").mkdir(parents=True)
        (self.root / "local").mkdir()
        (self.root / "evidence").mkdir()
        self.source = self.root / "code" / "cluster.py"
        self.source.write_bytes(b"fixed harmless guard fixture")
        self.base = self.root / "base.tar"
        self.worker = self.root / "worker.tar"
        self.base.write_bytes(b"base image fixture")
        self.worker.write_bytes(b"worker image fixture")
        self.sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()

    def test_hash_mismatch_stops_before_loading_harness_or_running_any_command(self):
        with mock.patch.object(prepare_runtime.importlib.util, "spec_from_file_location") as load:
            with self.assertRaises(RuntimeError):
                prepare_runtime.prepare(self.root, self.base, self.sha(self.base),
                                        self.worker, self.sha(self.worker))
            load.assert_not_called()

    def test_each_mutation_reuses_existing_guard_and_exact_recorded_node_id(self):
        operations = []
        receipt = {"node_id": "exact-node-id", "kube_system_uid": "exact-system-uid"}
        (self.root / "local" / "ownership.json").write_text(json.dumps(receipt), encoding="utf-8")

        def guard():
            operations.append("guard")

        def command(arguments, timeout=60):
            self.assertEqual(operations[-1], "guard")
            operations.append(arguments)
            return types.SimpleNamespace(returncode=0, stderr="")

        def populate(module):
            module.guard = guard
            module.command = command
            module.NAME = "dynamic-containers-lab"
            module.LOCAL = self.root / "local"
            module.EVIDENCE = self.root / "evidence"

        spec = types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=populate))
        with mock.patch.object(prepare_runtime, "FROZEN_CLUSTER_SHA256", self.sha(self.source)), \
                mock.patch.object(prepare_runtime.importlib.util, "spec_from_file_location", return_value=spec), \
                mock.patch.object(prepare_runtime.importlib.util, "module_from_spec",
                                  return_value=types.SimpleNamespace()):
            prepare_runtime.prepare(self.root, self.base, self.sha(self.base),
                                    self.worker, self.sha(self.worker))
        mutations = [item for item in operations if isinstance(item, list)]
        self.assertEqual(mutations[0], ["podman", "update", "--cpus", "4", "--memory", "8g", "exact-node-id"])
        self.assertEqual(len(mutations), 3)
        for item in mutations[1:]:
            self.assertEqual(item[:3], ["kind", "load", "image-archive"])
            self.assertEqual(item[-2:], ["--name", "dynamic-containers-lab"])
        self.assertEqual(operations[-1], "guard")

    def test_failed_ownership_guard_prevents_mutation(self):
        command = mock.Mock()
        spec = types.SimpleNamespace(loader=types.SimpleNamespace(
            exec_module=lambda module: (
                setattr(module, "guard", mock.Mock(side_effect=RuntimeError("ownership rejected"))),
                setattr(module, "command", command))))
        with mock.patch.object(prepare_runtime, "FROZEN_CLUSTER_SHA256", self.sha(self.source)), \
                mock.patch.object(prepare_runtime.importlib.util, "spec_from_file_location", return_value=spec), \
                mock.patch.object(prepare_runtime.importlib.util, "module_from_spec",
                                  return_value=types.SimpleNamespace()):
            with self.assertRaisesRegex(RuntimeError, "ownership rejected"):
                prepare_runtime.prepare(self.root, self.base, self.sha(self.base),
                                        self.worker, self.sha(self.worker))
        command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
