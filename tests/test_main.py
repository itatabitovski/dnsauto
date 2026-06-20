from unittest.mock import MagicMock

import argparse

import pytest

import main


class TestIsValidRecord:
    def test_matching_suffix(self):
        assert main.is_valid_record("app.example.com", "example.com") is True

    def test_subdomain_matching_suffix(self):
        assert main.is_valid_record("a.b.example.com", "example.com") is True

    def test_non_matching_suffix(self):
        assert main.is_valid_record("app.other.com", "example.com") is False

    def test_suffix_with_trailing_dot(self):
        assert main.is_valid_record("app.example.com", "example.com.") is True

    def test_exact_suffix_match(self):
        assert main.is_valid_record("example.com", "example.com") is True

    def test_invalid_dns_name(self):
        assert main.is_valid_record("", "example.com") is False


class TestIsValidIpAddress:
    def test_valid_ipv4(self):
        result = main.is_valid_ipaddress("192.168.1.1")
        assert str(result) == "192.168.1.1"

    def test_valid_ipv6(self):
        result = main.is_valid_ipaddress("::1")
        assert str(result) == "::1"

    def test_invalid_ip(self):
        with pytest.raises(argparse.ArgumentTypeError):
            main.is_valid_ipaddress("not-an-ip")


class TestGetRecord:
    def test_returns_record_when_found(self):
        client = MagicMock()
        record = MagicMock()
        client.dns.records.list.return_value.result = [record]
        assert main.get_record(client, "zone1", "app.example.com", "A") is record

    def test_returns_none_when_empty(self):
        client = MagicMock()
        client.dns.records.list.return_value.result = []
        assert main.get_record(client, "zone1", "app.example.com", "A") is None

    def test_uses_exact_name_filter(self):
        client = MagicMock()
        client.dns.records.list.return_value.result = []
        main.get_record(client, "zone1", "app.example.com", "A")
        client.dns.records.list.assert_called_once_with(
            zone_id="zone1",
            name={"exact": "app.example.com"},
            type="A",
        )


class TestGetZone:
    def _zone(self, name, id="id"):
        z = MagicMock()
        z.name = name
        z.id = id
        return z

    def test_single_zone_no_domain(self):
        client = MagicMock()
        zone = self._zone("example.com")
        client.zones.list.return_value.result = [zone]
        assert main.get_zone(client, None) is zone

    def test_multiple_zones_no_domain_exits(self):
        client = MagicMock()
        client.zones.list.return_value.result = [
            self._zone("a.com"),
            self._zone("b.com"),
        ]
        with pytest.raises(SystemExit):
            main.get_zone(client, None)

    def test_no_zones_exits(self):
        client = MagicMock()
        client.zones.list.return_value.result = []
        with pytest.raises(SystemExit):
            main.get_zone(client, None)

    def test_domain_match(self):
        client = MagicMock()
        zone = self._zone("example.com")
        client.zones.list.return_value.result = [zone]
        assert main.get_zone(client, "app.example.com") is zone

    def test_domain_no_match_exits(self):
        client = MagicMock()
        client.zones.list.return_value.result = [self._zone("other.com")]
        with pytest.raises(SystemExit):
            main.get_zone(client, "app.example.com")

    def test_multiple_matches_picks_most_specific(self):
        client = MagicMock()
        base = self._zone("example.com", "base")
        specific = self._zone("sub.example.com", "specific")
        client.zones.list.return_value.result = [base, specific]
        result = main.get_zone(client, "host.sub.example.com")
        assert result.id == "specific"


class TestCfWrappers:
    def test_create_record_calls_api(self):
        client = MagicMock()
        main.create_record(
            client=client,
            zone_id="z",
            name="app.example.com",
            content="1.2.3.4",
            type="A",
            ttl=1,
            comment="Managed by dnsauto",
        )
        client.dns.records.create.assert_called_once_with(
            zone_id="z",
            ttl=1,
            name="app.example.com",
            content="1.2.3.4",
            type="A",
            comment="Managed by dnsauto",
            proxied=False,
        )

    def test_delete_record_calls_api(self):
        client = MagicMock()
        main.delete_record(client, "z", "rec1")
        client.dns.records.delete.assert_called_once_with(
            zone_id="z", dns_record_id="rec1"
        )

    def test_update_record_calls_api(self):
        client = MagicMock()
        main.update_record(
            client=client,
            zone_id="z",
            record_id="rec1",
            name="app.example.com",
            content="1.2.3.4",
            type="A",
            ttl=1,
        )
        client.dns.records.edit.assert_called_once_with(
            zone_id="z",
            dns_record_id="rec1",
            ttl=1,
            name="app.example.com",
            content="1.2.3.4",
            type="A",
            proxied=False,
        )


class TestArgsParse:
    def test_a_record_with_ip(self, monkeypatch, monkeypatch_argv):
        monkeypatch_argv("--record-type", "A", "--ip", "1.2.3.4")
        args = main.args_parse()
        assert args.record_type == "A"
        assert str(args.ip) == "1.2.3.4"

    def test_cname_record_with_target(self, monkeypatch, monkeypatch_argv):
        monkeypatch_argv("--record-type", "CNAME", "--target", "example.com")
        args = main.args_parse()
        assert args.record_type == "CNAME"
        assert args.target == "example.com"

    def test_a_record_missing_ip_exits(self, monkeypatch, monkeypatch_argv):
        monkeypatch.setenv("RECORD_TYPE_A_IP", "")
        monkeypatch_argv("--record-type", "A")
        with pytest.raises(SystemExit):
            main.args_parse()

    def test_cname_missing_target_exits(self, monkeypatch, monkeypatch_argv):
        monkeypatch.setenv("RECORD_TYPE_CNAME_TARGET", "")
        monkeypatch_argv("--record-type", "CNAME")
        with pytest.raises(SystemExit):
            main.args_parse()

    def test_ip_from_env_validated(self, monkeypatch, monkeypatch_argv):
        monkeypatch.setenv("RECORD_TYPE_A_IP", "not-an-ip")
        monkeypatch_argv("--record-type", "A")
        with pytest.raises(SystemExit):
            main.args_parse()

    def test_allowed_suffix_from_env(self, monkeypatch, monkeypatch_argv):
        monkeypatch.setenv("ALLOWED_SUFFIX", "example.com")
        monkeypatch_argv("--record-type", "A", "--ip", "1.2.3.4")
        args = main.args_parse()
        assert args.allowed_suffix == "example.com"
