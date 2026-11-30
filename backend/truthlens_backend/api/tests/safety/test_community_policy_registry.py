"""Regression coverage for versioned, publicly visible Community policy text."""

import json
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase, APIClient

from api.community_policy import (
    COMMUNITY_POLICY_VERSION,
    COMMUNITY_VIOLATION_CHOICES,
    community_policy_payload,
    community_policy_supports_account_enforcement,
)
from api.community_governance_contract import restriction_capabilities_payload


class CommunityPolicyRegistryTests(SimpleTestCase):
    def test_archived_versions_preserve_complete_original_policy(self):
        # Captured from main e483e457 before the Phase E integration.
        snapshot = json.loads(
            Path(__file__).with_name("community_policy_legacy_snapshot.json").read_text(
                encoding="utf-8"
            )
        )
        for version, record in snapshot["versions"].items():
            with self.subTest(version=version):
                payload = community_policy_payload(version)
                version_history = payload.pop("versions")
                self.assertIsNone(payload.pop("public_explanation"))
                self.assertEqual(
                    payload,
                    {
                        "title": snapshot["title"],
                        "version": version,
                        "published_on": record["published_on"],
                        "summary": record["summary"],
                        "reporting_note": snapshot["reporting_note"],
                        "verification_boundary": snapshot["verification_boundary"],
                        "rules": snapshot["rules"],
                        "account_enforcement": record["account_enforcement"],
                    },
                )
                archived_record = next(
                    item for item in version_history if item["version"] == version
                )
                self.assertEqual(
                    archived_record,
                    {
                        "version": version,
                        "published_on": record["published_on"],
                        "summary": record["summary"],
                        "current": False,
                    },
                )

    def test_v12_preserves_rule_codes_and_account_action_authority(self):
        old = community_policy_payload("1.1")
        new = community_policy_payload("1.2")
        self.assertEqual(
            [(item["code"], item["title"]) for item in old["rules"]],
            [(item["code"], item["title"]) for item in new["rules"]],
        )
        self.assertEqual(
            tuple((item["code"], item["title"]) for item in new["rules"]),
            COMMUNITY_VIOLATION_CHOICES,
        )
        self.assertFalse(community_policy_supports_account_enforcement("1.0"))
        self.assertTrue(community_policy_supports_account_enforcement("1.1"))
        self.assertTrue(community_policy_supports_account_enforcement("1.2"))
        self.assertFalse(community_policy_supports_account_enforcement("9.9"))

    def test_v12_explains_staff_flags_and_preserves_review_and_scope_rights(self):
        policy = community_policy_payload("1.2")
        self.assertIn("Platform Staff", policy["reporting_note"])
        self.assertIn("Neither a report nor a Staff flag", policy["reporting_note"])
        explanation = policy["public_explanation"]
        self.assertIn("flags a discussion", explanation["process_steps"][0]["description"])
        self.assertIn("stays removed", explanation["content_reconsideration"])
        self.assertIn("separate", explanation["account_action_review"])
        enforcement = policy["account_enforcement"]
        self.assertIn("one review", enforcement["review_right"])
        self.assertIn("stays in place", enforcement["review_right"])
        self.assertIn("expired temporary restrictions", enforcement["review_right"])
        self.assertIn("warnings", enforcement["review_right"])
        self.assertIn("another account", enforcement["ban_evasion"])
        self.assertIn("user profile directly", enforcement["profile_reporting_limitation"])
        self.assertIn("while restricted", enforcement["reporting_while_restricted"])

    def test_policy_payload_is_isolated_from_mutation(self):
        original = community_policy_payload("1.2")
        changed = community_policy_payload("1.2")
        changed["rules"][0]["examples"].append("Not a policy example")
        changed["account_enforcement"]["actions"][0]["description"] = "Changed"
        changed["public_explanation"]["restriction_capabilities"]["available"].clear()
        self.assertEqual(community_policy_payload("1.2"), original)

    def test_v12_capability_description_is_frozen(self):
        expected = community_policy_payload("1.2")["public_explanation"][
            "restriction_capabilities"
        ]
        if COMMUNITY_POLICY_VERSION == "1.2":
            self.assertEqual(expected, restriction_capabilities_payload())
        with patch(
            "api.community_governance_contract.restriction_capabilities_payload",
            return_value={"available": [], "unavailable": []},
        ):
            self.assertEqual(
                community_policy_payload("1.2")["public_explanation"][
                    "restriction_capabilities"
                ],
                expected,
            )


    def test_v13_institutional_boundary_and_live_capabilities(self):
        policy = community_policy_payload("1.3")
        self.assertEqual(COMMUNITY_POLICY_VERSION, "1.3")
        self.assertEqual(policy["public_explanation"]["restriction_capabilities"], restriction_capabilities_payload())
        self.assertTrue(community_policy_supports_account_enforcement("1.3"))
        self.assertIn("do not earn personal", policy["public_explanation"]["partner_publishing"])
        self.assertIn("only if they did not personally publish them", policy["public_explanation"]["partner_publishing"])
        self.assertNotIn("partner_publishing", community_policy_payload("1.2")["public_explanation"])
        self.assertEqual(policy["rules"], community_policy_payload("1.2")["rules"])
        self.assertIn("partner posts", policy["reporting_note"].lower())


class CommunityPolicyVersionApiTests(APITestCase):
    def test_explicit_current_policy_version_matches_default(self):
        client = APIClient()
        url = reverse("community_guidelines")
        default = client.get(url)
        explicit = client.get(url, {"version": COMMUNITY_POLICY_VERSION})
        self.assertEqual(default.status_code, status.HTTP_200_OK)
        self.assertEqual(explicit.status_code, status.HTTP_200_OK)
        self.assertEqual(default.data, explicit.data)
