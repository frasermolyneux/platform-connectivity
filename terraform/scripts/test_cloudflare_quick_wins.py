import json
import unittest
from pathlib import Path


ZONES = Path(__file__).resolve().parents[1] / "zones"


class CloudflareQuickWinsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zones = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in ZONES.glob("*.json")
        ]
        cls.cloudflare_zones = [
            zone for zone in cls.zones if zone.get("dns_provider") == "cloudflare"
        ]
        cls.xtremeidiots = next(
            zone for zone in cls.cloudflare_zones if zone["name"] == "xtremeidiots.com"
        )

    def test_configured_managed_tls_versions_are_1_2_or_higher(self):
        managed = [
            zone for zone in self.cloudflare_zones
            if zone.get("management") == "terraform"
        ]
        managed.extend(
            zone["cloudflare"]
            for zone in self.zones
            if zone.get("cloudflare", {}).get("management") == "terraform"
        )
        self.assertTrue(managed)
        for zone in managed:
            with self.subTest(zone=zone.get("name", "migration")):
                tls = zone.get("settings", {}).get("min_tls_version")
                if tls is None:
                    self.assertTrue(zone.get("import_existing"))
                    self.assertTrue(zone.get("settings_preserve_existing"))
                else:
                    self.assertIn(tls, ("1.2", "1.3"))

    def test_imported_zones_do_not_claim_custom_firewall(self):
        adopted = [
            zone.get("cloudflare", zone)
            for zone in self.zones
            if zone.get("name") != "molyneux.io"
            and zone.get("cloudflare", zone).get("import_existing")
        ]
        self.assertTrue(adopted)
        for zone in adopted:
            with self.subTest(zone=zone.get("name", "migration")):
                self.assertIs(zone.get("waf_custom_rules_enabled"), False)

    def test_idp_runtime_inventory_skips_only_browser_integrity_check(self):
        zone = next(zone for zone in self.zones if zone["name"] == "molyneux.io")
        cloudflare = zone["cloudflare"]
        self.assertTrue(cloudflare["waf_custom_rules_enabled"])
        rules = cloudflare["waf_custom_ruleset"]["rules"]
        self.assertEqual(len(rules), 1)
        rule = rules[0]
        self.assertEqual(
            rule["expression"],
            '(http.host eq "idp.molyneux.io" and http.request.method eq "POST" '
            'and http.request.uri.path eq "/api/inventory/runtime")',
        )
        self.assertEqual(rule["action"], "skip")
        self.assertEqual(rule["action_parameters"], {"products": ["bic"]})
        self.assertTrue(rule["enabled"])

    def test_imported_microsoft_service_aliases_are_dns_only(self):
        names = {
            "autodiscover",
            "enterpriseenrollment",
            "enterpriseregistration",
            "selector1._domainkey",
            "selector2._domainkey",
        }
        for zone in self.zones:
            cloudflare = zone.get("cloudflare", zone)
            for record in cloudflare.get("records", []):
                if record.get("import_existing") and record.get("name") in names:
                    with self.subTest(zone=zone["name"], record=record["name"]):
                        self.assertFalse(record["proxied"])

    def test_retired_tcadmin_configuration_is_absent(self):
        self.assertNotIn("tcadmin", json.dumps(self.xtremeidiots).lower())

    def test_xtremeidiots_bot_controls_return_to_default_allow_behavior(self):
        self.assertEqual(self.xtremeidiots["bot_management"]["fight_mode"], False)
        self.assertEqual(
            self.xtremeidiots["bot_management"]["sbfm_definitely_automated"],
            "allow",
        )
        self.assertEqual(self.xtremeidiots["bot_management"]["sbfm_verified_bots"], "allow")
        self.assertNotIn("sbfm_likely_automated", self.xtremeidiots["bot_management"])
        self.assertEqual(self.xtremeidiots["management"], "terraform")
        self.assertEqual(
            [zone["name"] for zone in self.cloudflare_zones if "bot_management" in zone],
            ["xtremeidiots.com"],
        )
        self.assertNotIn("bot_management", self.xtremeidiots["settings"])

    def test_rate_limits_target_www_and_describe_their_thresholds(self):
        rules = self.xtremeidiots["rulesets"]["http_ratelimit"]["rules"]
        self.assertEqual(len(rules), 2)
        expected = [
            (50, 10, "50 requests in 10 seconds - Challenge"),
            (150, 60, "150 requests in 1 minute - Challenge"),
        ]
        for rule, (requests, period, description) in zip(rules, expected):
            self.assertEqual(rule["expression"], '(http.host eq "www.xtremeidiots.com")')
            self.assertEqual(rule["action"], "managed_challenge")
            self.assertTrue(rule["enabled"])
            self.assertEqual(rule["ratelimit"]["requests_per_period"], requests)
            self.assertEqual(rule["ratelimit"]["period"], period)
            self.assertEqual(rule["description"], description)

    def test_managed_waf_runs_without_duc_exclusions(self):
        rules = self.xtremeidiots["rulesets"]["http_request_firewall_managed"]["rules"]
        execute_rules = [rule for rule in rules if rule["action"] == "execute"]
        self.assertEqual(len(execute_rules), 3)
        for rule in execute_rules:
            self.assertEqual(rule["action"], "execute")
            self.assertTrue(rule["enabled"])
            self.assertEqual(rule["expression"], "true")

    def test_acp_upload_exception_skips_only_the_false_positive_before_execution(self):
        rules = self.xtremeidiots["rulesets"]["http_request_firewall_managed"]["rules"]
        exceptions = [rule for rule in rules if rule["action"] == "skip"]
        self.assertEqual(len(exceptions), 1)
        exception = exceptions[0]
        self.assertEqual(exception["ref"], "invision_acp_application_upload")
        self.assertTrue(exception["enabled"])
        self.assertEqual(exception["action_parameters"], {
            "rules": {
                "efb7b8c949ac4650a09736fc376e9aee": [
                    "0f2da91cec674eb58006929e824b817c"
                ]
            }
        })
        execute = next(
            rule for rule in rules
            if rule["action"] == "execute"
            and rule["action_parameters"]["id"] == "efb7b8c949ac4650a09736fc376e9aee"
        )
        self.assertLess(rules.index(exception), rules.index(execute))

    def test_acp_upload_exception_requires_exact_endpoint_and_unambiguous_arguments(self):
        rules = self.xtremeidiots["rulesets"]["http_request_firewall_managed"]["rules"]
        exception = next(
            rule for rule in rules if rule["ref"] == "invision_acp_application_upload"
        )
        expected = (
            '(http.host in {"test.xtremeidiots.com" "xtremeidiots.com" '
            '"www.xtremeidiots.com"} and http.request.method eq "POST" '
            'and http.request.uri.path eq "/admin/"'
        )
        for key, value in [
            ("app", "core"), ("module", "applications"),
            ("controller", "applications"), ("do", "upload"),
        ]:
            expected += (
                f' and any(http.request.uri.args["{key}"][*] eq "{value}")'
                f' and not any(http.request.uri.args["{key}"][*] ne "{value}")'
            )
        self.assertEqual(exception["expression"], expected + ")")

    def test_free_waf_scopes_only_declared_proxied_web_hosts(self):
        expected = {
            "bishopsbees.co.uk": {"bishopsbees.co.uk", "www.bishopsbees.co.uk", "staging.bishopsbees.co.uk"},
            "bqba.co.uk": {"bqba.co.uk", "www.bqba.co.uk"},
            "buckfastqueen.co.uk": {"buckfastqueen.co.uk", "www.buckfastqueen.co.uk"},
            "dm-electricalservices.co.uk": {"dm-electricalservices.co.uk", "www.dm-electricalservices.co.uk"},
            "moanclub.com": {"moanclub.com", "www.moanclub.com"},
            "mx-mail.io": {"mx-mail.io", "www.mx-mail.io"},
            "queensforsale.co.uk": {"queensforsale.co.uk", "www.queensforsale.co.uk"},
            "talkwithtiles.com": {"talkwithtiles.com", "www.talkwithtiles.com"},
            "xtremeidiots.net": {"redirect.xtremeidiots.net"},
        }
        actual = {
            zone["name"]: set(zone["managed_waf_hostnames"])
            for zone in self.cloudflare_zones if zone.get("managed_waf_hostnames")
        }
        self.assertEqual(actual, expected)
        for zone in self.cloudflare_zones:
            if zone["name"] not in expected:
                continue
            proxied = {
                zone["name"] if record["name"] == "@" else record["name"] + "." + zone["name"]
                for record in zone["records"]
                if record.get("proxied") and record["type"] in ("A", "AAAA", "CNAME")
            }
            self.assertLessEqual(expected[zone["name"]], proxied)


if __name__ == "__main__":
    unittest.main()
