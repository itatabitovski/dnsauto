import argparse
import ipaddress
import json
import logging
import os
import signal
import sys
import time
from typing import Literal

import dns.exception
import dns.name
import docker
from cloudflare import BadRequestError, Cloudflare
from cloudflare.types.dns.record_response import RecordResponse
from cloudflare.types.zones import Zone

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("dnsauto")


def get_record(
    client: Cloudflare,
    zone_id: str,
    name: str,
    record_type: Literal["A", "CNAME"],
) -> RecordResponse | None:
    res = client.dns.records.list(
        zone_id=zone_id,
        name={"exact": name},
        type=record_type,
    )
    if not res.result:
        return None
    return res.result[0]


def create_record(
    client: Cloudflare,
    zone_id: str,
    name: str,
    content: str,
    type: Literal["A", "CNAME"],
    ttl: int,
    comment: str,
) -> None:
    client.dns.records.create(
        zone_id=zone_id,
        ttl=ttl,
        name=name,
        content=content,
        type=type,
        comment=comment,
        proxied=False,
    )


def delete_record(client: Cloudflare, zone_id: str, record_id: str) -> None:
    client.dns.records.delete(
        zone_id=zone_id,
        dns_record_id=record_id,
    )


def update_record(
    client: Cloudflare,
    zone_id: str,
    record_id: str,
    name: str,
    content: str,
    type: Literal["A", "CNAME"],
    ttl: int,
) -> None:
    client.dns.records.edit(
        zone_id=zone_id,
        dns_record_id=record_id,
        ttl=ttl,
        name=name,
        content=content,
        type=type,
        proxied=False,
    )


def get_zone(client: Cloudflare, domain: str | None) -> Zone:
    res = client.zones.list()
    zones = res.result

    if not zones:
        logger.error("no zones available for this Cloudflare token")
        sys.exit(1)

    if domain:
        domain = domain.rstrip(".")
        matches = [
            z for z in zones if domain == z.name or domain.endswith(f".{z.name}")
        ]
        if not matches:
            logger.error(
                "no zone matches domain %s (available: %s)",
                domain,
                ", ".join(z.name for z in zones),
            )
            sys.exit(1)
        if len(matches) > 1:
            zone = max(matches, key=lambda z: len(z.name))
            logger.warning("multiple zones match %s, using %s", domain, zone.name)
            return zone
        return matches[0]

    if len(zones) > 1:
        logger.error(
            "token has access to %d zones; set ALLOWED_SUFFIX to select one: %s",
            len(zones),
            ", ".join(z.name for z in zones),
        )
        sys.exit(1)
    return zones[0]


def is_valid_record(record: str, allowed_suffix: str) -> bool:
    try:
        name = dns.name.from_text(record)
    except dns.exception.DNSException:
        return False
    suffix = allowed_suffix.rstrip(".")
    full = str(name).rstrip(".")
    return full == suffix or full.endswith(f".{suffix}")


def is_valid_ipaddress(ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    try:
        return ipaddress.ip_address(ip)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid IP address: {ip}")


def args_parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="dnsauto - automatic DNS records for containers."
    )
    parser.add_argument(
        "--record-type",
        default=os.environ.get("RECORD_TYPE", "A"),
        choices=["A", "CNAME"],
        help="Record type to create (env: RECORD_TYPE)",
    )
    parser.add_argument(
        "--ip",
        type=is_valid_ipaddress,
        default=os.environ.get("RECORD_TYPE_A_IP"),
        help="Target IP address for A record (env: RECORD_TYPE_A_IP)",
    )
    parser.add_argument(
        "--target",
        default=os.environ.get("RECORD_TYPE_CNAME_TARGET"),
        help="Target DNS for CNAME record (env: RECORD_TYPE_CNAME_TARGET)",
    )
    parser.add_argument(
        "--allowed-suffix",
        default=os.environ.get("ALLOWED_SUFFIX"),
        help="Allowed suffix for the records (env: ALLOWED_SUFFIX)",
    )
    args = parser.parse_args()

    if args.ip and isinstance(args.ip, str):
        args.ip = is_valid_ipaddress(args.ip)

    if args.record_type == "A" and not args.ip:
        logger.error(
            "IP address is required when record type is A (set RECORD_TYPE_A_IP or pass --ip)"
        )
        sys.exit(1)
    if args.record_type == "CNAME" and not args.target:
        logger.error(
            "Target DNS is required when record type is CNAME (set RECORD_TYPE_CNAME_TARGET or pass --target)"
        )
        sys.exit(1)

    return args


def main() -> None:
    args = args_parse()

    record_type = args.record_type
    if record_type == "A":
        record_content = str(args.ip)
        logger.info("using IP %s", args.ip)
    else:
        record_content = args.target
        logger.info("using domain %s", args.target)

    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not token:
        logger.error("CLOUDFLARE_API_TOKEN environment variable is not set")
        sys.exit(1)

    cf = Cloudflare(api_token=token)

    zone = get_zone(cf, args.allowed_suffix)
    logger.info("using zone %s (%s)", zone.name, zone.id)

    dock = docker.from_env()

    event_filters = {
        "type": "container",
        "event": ["start", "stop"],
        "label": ["dnsauto.enable=true"],
    }

    def _shutdown(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _shutdown)

    try:
        while True:
            try:
                for event in dock.events(decode=True, filters=event_filters):
                    logger.debug("received event: %s", json.dumps(event, indent=2))

                    try:
                        action = event["status"]
                        labels = event["Actor"]["Attributes"]

                        if "dnsauto.cf.record" in labels:
                            record_name = labels["dnsauto.cf.record"]
                            if args.allowed_suffix and not is_valid_record(
                                record_name, args.allowed_suffix
                            ):
                                logger.warning(
                                    "skipping container %s: record %s does not match allowed suffix",
                                    labels["name"],
                                    record_name,
                                )
                                continue

                        if action == "start":
                            if "dnsauto.cf.record" not in labels:
                                logger.info(
                                    "container started: %s",
                                    labels.get("name", "unknown"),
                                )
                                continue
                            record_name = labels["dnsauto.cf.record"]
                            existing = get_record(
                                client=cf,
                                zone_id=zone.id,
                                name=record_name,
                                record_type=args.record_type,
                            )

                            if existing:
                                logger.info("record: %s already exists", record_name)
                                if existing.content != record_content:
                                    logger.info(
                                        "updating existing record: %s", record_name
                                    )
                                    update_record(
                                        client=cf,
                                        zone_id=zone.id,
                                        record_id=existing.id,
                                        name=record_name,
                                        type=record_type,
                                        content=record_content,
                                        ttl=1,
                                    )
                                continue

                            logger.info("creating new record: %s", record_name)
                            create_record(
                                client=cf,
                                zone_id=zone.id,
                                name=record_name,
                                type=record_type,
                                content=record_content,
                                ttl=1,
                                comment="Managed by dnsauto",
                            )

                        if action == "stop":
                            if "dnsauto.cf.record" not in labels:
                                logger.info(
                                    "container stopped: %s",
                                    labels.get("name", "unknown"),
                                )
                                continue

                            record_name = labels["dnsauto.cf.record"]
                            logger.info(
                                "container stopped: %s", labels.get("name", "unknown")
                            )
                            existing = get_record(
                                client=cf,
                                zone_id=zone.id,
                                name=record_name,
                                record_type=args.record_type,
                            )
                            if existing:
                                logger.info("deleting record: %s", record_name)
                                delete_record(
                                    client=cf,
                                    zone_id=zone.id,
                                    record_id=existing.id,
                                )
                            else:
                                logger.info("no record to delete for: %s", record_name)
                    except BadRequestError as e:
                        logger.warning("cloudflare rejected operation: %s", e)
                        continue
                    except Exception:
                        logger.exception("failed to process event")
                        continue
            except Exception:
                logger.exception("event stream error, reconnecting in 5s")
                time.sleep(5)
    except KeyboardInterrupt:
        logger.info("received interrupt signal, shutting down")
        sys.exit(0)


if __name__ == "__main__":
    main()
