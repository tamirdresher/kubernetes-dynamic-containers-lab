"""Offline refusal cases for the disposable cluster's destructive operation."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.lab import Lab


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        self.lab = Lab(Path("unused"))
        self.lab.node_id = "original-node"
        self.lab.system_uid = "original-namespace"
        self.lab.node_image = "test-node"
        self.lab.images[self.lab.node_image] = "original-image"
        self.node = {
            "Id": self.lab.node_id,
            "Image": "original-image",
            "Config": {
                "Labels": {
                    "experiment.owner": self.lab.name,
                    "io.x-k8s.kind.cluster": self.lab.name,
                },
            },
        }

    def check_refusal(self, reason, *other_reads):
        responses = [json.dumps([self.node]), *other_reads]
        with patch("examples.lab.command", side_effect=responses) as command:
            with self.assertRaisesRegex(RuntimeError, reason):
                self.lab.close()
            self.assertFalse(any("delete" in call.args or "rm" in call.args for call in command.call_args_list))

    def test_kind_name_alone_is_not_ownership(self):
        del self.node["Config"]["Labels"]["experiment.owner"]
        self.check_refusal("Node owner")

    def test_replaced_node_with_copied_labels(self):
        self.node["Id"] = "replacement"
        self.check_refusal("Node ID")

    def test_recreated_control_plane_on_original_node(self):
        self.check_refusal("kube-system UID", "replacement")

    def test_kind_delete_would_include_another_node(self):
        self.check_refusal("cluster membership", self.lab.system_uid, self.lab.node_id + "\nother-node")
