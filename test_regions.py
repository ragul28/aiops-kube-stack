import unittest
from unittest.mock import patch
from scripts.regions import inventory


class RegionInventory(unittest.TestCase):
    @patch("scripts.regions.aws")
    def test_partial_inventory(self, aws):
        quota = {"QuotaCode": "Q1", "QuotaName": "clusters", "Value": 10}
        aws.side_effect = [{"clusters": ["demo"]}, RuntimeError("denied"),
                           {"Services": [{"ServiceCode": "eks"}]},
                           {"Quotas": [quota]}, {"Quotas": [dict(quota, Value=20)]}]
        report = inventory("region")
        self.assertEqual(report["quotas"]["eks"]["Q1"],
                         {"name": "clusters", "default": 10, "applied": 20})
        self.assertIn("ecr describe-repositories", report["errors"])
