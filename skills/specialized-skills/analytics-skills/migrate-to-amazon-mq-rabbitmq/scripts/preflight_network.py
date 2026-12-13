#!/usr/bin/env python3
"""Read-only network pre-flight for creating an Amazon MQ for RabbitMQ broker.

Run before `aws mq create-broker` to catch, deterministically, the network conditions that
otherwise surface only after a 15-20 minute broker creation.

Usage:
  python3 preflight_network.py --create-broker-json create-broker.json --region us-east-1 \
      [--client-cidr 192.168.10.0/24 ...]
  python3 preflight_network.py --subnet-ids subnet-0a.. subnet-0b.. subnet-0c.. \
      --security-groups sg-0a.. --deployment-mode CLUSTER_MULTI_AZ \
      --publicly-accessible false --region us-east-1 [--client-cidr <CIDR> ...]

Exit codes: 0 = all PASS, 1 = WARNs only, 2 = at least one FAIL, 3 = could not evaluate
            (invalid or placeholder input, a bad option, AWS CLI missing, no usable credential,
            an AWS error, timeout or non-JSON output from describe-subnets or
            describe-security-groups, a VpcId from describe-subnets that is not a well-formed
            VPC id, or Python older than 3.10, with one FATAL: line on stderr). A malformed
            VpcId is an internal error in what AWS returned, not a network condition, so it is
            exit 3, never a FAIL, and it never reaches a --filters value. A failing describe-availability-zones,
            describe-vpcs, describe-route-tables or describe-network-acls call is not exit 3:
            the checks that need it are "not checked" WARNs naming the call, and the rest run.

AWS access: runs the AWS CLI with the caller's own credentials, as an argument list (never a
shell), for six read-only calls only: ec2 describe-subnets, describe-availability-zones,
describe-vpcs, describe-security-groups, describe-route-tables, describe-network-acls. Minimum
IAM permissions: ec2:DescribeSubnets, ec2:DescribeAvailabilityZones, ec2:DescribeVpcs,
ec2:DescribeSecurityGroups, ec2:DescribeRouteTables, ec2:DescribeNetworkAcls (without the last
two, C5 and C6 are reported as not checked; without ec2:DescribeAvailabilityZones, C1 of a
cluster; without ec2:DescribeVpcs, the VPC parts of C3, C4 and C6). It creates and changes
nothing. It reads no
environment variables and no credentials itself; the AWS CLI resolves credentials as usual.
Output holds subnet, VPC, security-group and network ACL IDs, CIDRs and this host's private IP,
never credentials. To find this host's IP it opens a UDP socket without sending any packet.

Checks:
  C1 subnet-cardinality  matches the deployment mode. A SINGLE_INSTANCE takes exactly 1 subnet
                         (another count is a FAIL). For a private CLUSTER_MULTI_AZ the
                         recommended layout is one subnet per Availability Zone, up to 3 (3, or
                         2 in a 2-AZ region). Fewer subnets are
                         a WARN, not a FAIL: the CreateBroker API reference requires only at
                         least one subnet for a private cluster (SubnetIds); with
                         fewer subnets the client-facing VPC endpoint ENIs sit in fewer
                         Availability Zones than the recommended one subnet per AZ, up to 3 (a
                         private cluster's nodes run in the service account, and the subnets
                         hold only those ENIs). It sets no upper limit, and no AWS page says
                         what more subnets than the recommended count add: that is a WARN that
                         asks to remove subnets down to the recommended count or to keep the
                         layout knowingly. main refuses an empty
                         SubnetIds for a private broker before any AWS call (exit 3); run()
                         itself makes a cluster with no subnet a FAIL. Two subnets in one AZ are
                         a C2 FAIL. When describe-availability-zones fails, or lists no
                         available Availability Zone, a cluster's C1 is a "not checked" WARN
                         (grant ec2:DescribeAvailabilityZones and run again, or confirm the
                         count by hand; for an expired or invalid security token, such as
                         ExpiredToken or InvalidClientTokenId, it names that cause and says to
                         refresh the credentials and run the pre-flight again, as do the
                         describe-vpcs WARNs); a single instance is still checked
  C2 subnet-consistency  all subnets exist, are in one VPC and in distinct AZs, and each has a
                         free IPv4 address for the broker (AvailableIpAddressCount counts free
                         IPv4 addresses, so an IPv6-only subnet, with Ipv6Native or no
                         CidrBlock, is not judged, nor is a record without the count; a count
                         that is not an integer is exit 3)
  C2 sg-vpc              every security group is in the subnets' VPC
  C3 sg-ingress-<port>   TCP 443 (management) and 5671 (AMQPS) are allowed from the whole VPC,
                         from every --client-cidr range, or from this host (the union of the
                         rules counts, however they split a range). A client range no rule
                         covers is a WARN that names it. Since a check FAILs only on a condition
                         that prevents any use of the broker (anything else is a named
                         warning), C3 is a FAIL only when no
                         usable broker traffic is left: no rule allows TCP 443 or TCP 5671 from
                         any address (then both port rows FAIL). Rules that allow the port only
                         from ranges that cover neither this host, the VPC nor a client range
                         are a WARN naming what is not covered; a port no rule allows from any
                         address while the other one is allowed is a WARN naming what the closed
                         port carries (443: the web console and the HTTP management API that the
                         definitions import uses; 5671: AMQPS client traffic). Ingress open to
                         the internet (0.0.0.0/0, ::/0, or public ranges that alone or together
                         are as wide as an IPv4 /8 or IPv6 /32) is a WARN. The optional
                         Prometheus ports (16001, or 16001-16003 on a cluster) are not checked.
                         When describe-vpcs fails, the rows are judged on this host and the
                         client ranges: a PASS or FAIL stands, and only a WARN that VPC-wide
                         ingress could have made a PASS (rules that cover neither this host nor
                         a client range; this host's IP unknown with no client range missing)
                         says "VPC not checked"; the open-to-the-internet, one port closed,
                         referenced group or prefix list, IPv6-only and client-range WARNs keep
                         their own text
  C3 host-ingress        a WARN, only when the VPC or client ranges pass on a port, with no
                         open rule there, but no rule can be seen to allow this host's IP there
                         (always the case when its IP is unknown: no source address, or a
                         link-local, loopback or unspecified one). It matters only if this host
                         runs the definitions import
  C4 host-reachability   for a private broker, is this host inside the VPC CIDRs (a heuristic:
                         VPN, Direct Connect or peering can reach the VPC from outside, so a
                         mismatch is a WARN); a public broker is a WARN, and is the only
                         row: public RabbitMQ brokers use no security groups, and a public
                         cluster no subnets (a public single instance names exactly one
                         subnet, checked offline), so C1-C3, C5 and C6 do not apply and no
                         AWS call is made. Its detail asks the user to remove any SecurityGroups,
                         or a cluster's SubnetIds, still listed. PubliclyAccessible in
                         create-broker.json must be a JSON boolean, and must agree with
                         --publicly-accessible when both are given (exit 3 otherwise). When
                         describe-vpcs fails, a private broker's C4 is a "not checked" WARN
  C5 subnet-private      for a private broker, a subnet that auto-assigns public IPs or routes
                         0.0.0.0/0 (or ::/0) to an internet gateway is a WARN: it looks like a
                         public subnet (often a default-VPC subnet). A subnet that no returned
                         route table applies to (none associated with it, and no live main
                         table) is a "routes not checked" WARN, never a PASS
  C6 subnet-nacl         for a private broker, each subnet's network ACL (stateless, rules in
                         order, first match wins) allows TCP 443 and 5671 in, and the return
                         traffic out to TCP 32768-65535, for every --client-cidr and this host
                         when its IP is known, or, without --client-cidr, this host and the VPC
                         CIDRs. C6 is a FAIL only when no checked target has usable broker
                         traffic. The checked targets are each --client-cidr range and this host
                         inside the VPC or, without --client-cidr, the whole VPC IPv4 range (all
                         its CIDRs together) and this host inside the VPC. A target is stopped
                         when every address of it has both TCP 443 and 5671 in, or every port
                         of 32768-65535 out, denied, by the ACL of every broker subnet. A subnet
                         without the target's IP version counts as denying it; a target wholly
                         inside a broker subnet always has a way through it (the whole VPC IPv4
                         range is not: it can still be stopped). While some checked target gets
                         through, a stopped one is a WARN naming it. So with this host inside a
                         broker subnet C6 never FAILs; when this host gets through only because
                         of that, the WARN names that subnet and says that this host's own
                         subnet bypasses the network ACL, so the result says nothing about
                         clients elsewhere. Every other block is a WARN that names the blocked
                         part:
                         only one of 443 and 5671, part of the range, part of 32768-65535, a
                         block in only some broker subnets, this host outside the VPC (its IP is
                         a guess), the VPC IPv6 range, or only the return ports 1024-32767. Each
                         subnet's ACL is checked only for the IP versions that subnet has
                         (unknown: an IPv6 block is a WARN). A range wholly inside a broker
                         subnet is not checked against that subnet's ACL; a range partly inside
                         it is judged on that ACL's rules alone, and the detail may name the
                         whole range. Every blocked range it checks is named. A subnet that no
                         ACL came back for is a WARN ("no network ACL came back for <subnet>");
                         when the ACLs cannot be read, or no range could be checked, C6 is a
                         "not checked" WARN. When describe-vpcs fails, this host counts as
                         inside the VPC only when it is in a broker subnet, and without
                         --client-cidr the VPC is a "not checked" WARN. A C6 FAIL never rests
                         on data that was not read: when describe-vpcs fails and this host's IP
                         is known but in no broker subnet, whether it is a target that gets
                         through is unknown, so a block of every other checked target is a
                         WARN that names the stopped targets and says why. With no
                         host IP, a fully blocked set of client ranges is still a FAIL.
                         A --client-cidr of an IP version the subnets lack gets a C6 "not
                         checked" note, and C3 still checks it, so an IPv6 one on IPv4-only
                         subnets is also a C3 WARN (leaving it to C6 alone is not
                         ported)

This script only reports; the user decides at the broker-creation gate.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterable
from typing import Any, NoReturn

if sys.version_info < (3, 10):  # noqa: UP036 - the skill counts an older Python as no Python
    print(
        f"FATAL: this script needs Python 3.10 or later, not {sys.version.split()[0]}",
        file=sys.stderr,
    )
    sys.exit(3)

REQUIRED_PORTS = (443, 5671)
# The Gate 2 option for a "not checked" row that needed describe-vpcs.
GRANT_VPCS = "grant ec2:DescribeVpcs and run again, or confirm by hand"
# What each required port carries, for a C3 detail that names a closed port.
PORT_TRAFFIC = {
    443: "the web console and the HTTP management API that the definitions import uses",
    5671: "AMQPS client traffic",
}
# Return traffic goes to the client's ephemeral port: 32768-65535 covers Linux and Windows
# clients; NAT gateways, Lambda and Elastic Load Balancing use 1024-65535.
EPHEMERAL = (32768, 65535)
EPHEMERAL_LOW = (1024, 32767)
AWS_TIMEOUT_SECONDS = 60
MAX_INPUT_BYTES = 1024 * 1024
MODES = ("SINGLE_INSTANCE", "CLUSTER_MULTI_AZ")
# A floor, not an exact count: a private broker needs at least one network interface, so at
# least one free IPv4 address, in each of its subnets.
MIN_FREE_IPS = 1
SUBNET_RE = re.compile(r"^subnet-[0-9a-f]{8,17}\Z")  # anchored, and used with fullmatch
SG_RE = re.compile(r"^sg-[0-9a-f]{8,17}\Z")  # anchored, and used with fullmatch
# the VpcId AWS returns, checked before it goes into a --filters value (8 or 17 hex digits)
VPC_RE = re.compile(r"^vpc-[0-9a-f]{8}([0-9a-f]{9})?\Z")  # anchored, and used with fullmatch
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]{1,2}\Z")  # anchored, and used with fullmatch
OPEN_CIDRS = ("0.0.0.0/0", "::/0")
# A public range this wide (IPv4 /8 or wider, IPv6 /32 or wider) is treated like 0.0.0.0/0.
BROAD_PREFIX = {4: 8, 6: 32}
# Private, shared, loopback, "this network", multicast and reserved space is not the internet.
PRIVATE_NETS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "0.0.0.0/8",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "fc00::/7",
        "fe80::/10",
    )
)
PLACEHOLDER_MARKERS = ("CHANGE_ME", "REPLACE")

IpNet = ipaddress.IPv4Network | ipaddress.IPv6Network


class CannotEvaluate(RuntimeError):
    """Raised when the check cannot run; mapped to exit code 3."""


class AwsCallFailed(CannotEvaluate):
    """One AWS CLI call failed: an AWS error, a timeout or output that is not JSON. Exit 3,
    unless the caller can report the checks that need that call as "not checked"."""


# AWS CLI messages that mean no usable credential, which stays exit 3 whatever the call
CREDENTIAL_ERRORS = (
    "Unable to locate credentials",
    "Partial credentials found",
    "NoCredentialProviders",
    "The config profile",
)


def credential_error(e: CannotEvaluate) -> bool:
    """True when the AWS CLI failed because it has no usable credential."""
    return any(m in str(e) for m in CREDENTIAL_ERRORS)


# AWS CLI messages that mean an expired or invalid security token: a "not checked" WARN that
# asks the user to refresh the credentials, not to grant a permission
TOKEN_ERRORS = (
    "ExpiredToken",
    "security token included in the request is expired",
    "RequestExpired",
    "InvalidClientTokenId",
    "UnrecognizedClientException",
    "security token included in the request is invalid",
)
REFRESH = "refresh the credentials and run the pre-flight again"
TOKEN_CAUSE = "the AWS credentials have an expired or invalid security token"


def token_error(e: CannotEvaluate) -> bool:
    """True when the AWS CLI failed because the security token is expired or invalid."""
    return any(m in str(e) for m in TOKEN_ERRORS)


class Parser(argparse.ArgumentParser):
    """A bad or missing option exits 3 (could not evaluate), never 2, which means a FAIL."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"FATAL: could not evaluate: {message}", file=sys.stderr)
        sys.exit(3)


def _aws_cli() -> str | None:
    """Absolute path of the AWS CLI, or None when it is not installed."""
    return shutil.which("aws")


def _clean(text: str, limit: int = 500) -> str:
    """One printable line of at most `limit` characters (for AWS CLI error text)."""
    text = "".join(ch if ch.isprintable() else " " for ch in text).strip()
    return text if len(text) <= limit else text[:limit] + "..."


def aws(region: str, *args: str) -> dict[str, Any]:
    """Run one read-only AWS CLI call and return its parsed JSON output."""
    cli = _aws_cli()
    if not cli:
        raise CannotEvaluate(
            "AWS CLI not found on PATH; install AWS CLI v2 or run the checks by hand"
        )
    cmd = [cli, "--region", region, "--output", "json", *args]
    try:
        # UTF-8, not the locale's codec, which may be ASCII or lack bytes that UTF-8 uses. A bad
        # byte can only sit in free text such as a description, never in an ID, CIDR or port the
        # checks read, so it is replaced rather than stopping the run.
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=AWS_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise AwsCallFailed(
            f"aws {args[0]} {args[1]} timed out after {AWS_TIMEOUT_SECONDS} s"
        ) from e
    except OSError as e:
        raise CannotEvaluate(f"cannot execute the AWS CLI: {e.strerror}") from e
    if p.returncode != 0:
        raise AwsCallFailed(f"aws {args[0]} {args[1]} failed: {_clean(p.stderr)}")
    try:
        return json.loads(p.stdout) if p.stdout.strip() else {}
    except json.JSONDecodeError as e:
        raise AwsCallFailed(f"aws {args[0]} {args[1]} returned output that is not JSON") from e


def host_ip() -> str | None:
    """Primary outbound IPv4 address of this host (no packet is sent), or None if unknown.

    The socket is IPv4, so a host with no IPv4 route counts as unknown. A link-local, loopback or
    unspecified source address (a container can report 169.254.x.x) is not an address the broker
    would see, so it counts as unknown too."""
    s: socket.socket | None = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # unroutable on purpose; the kernel only picks a source IP
        ip = ipaddress.ip_address(s.getsockname()[0])
    except (OSError, ValueError):
        return None
    finally:
        if s is not None:
            s.close()
    if ip.is_link_local or ip.is_loopback or ip.is_unspecified:
        return None
    return str(ip)


# A field a public broker does not use: its command-line option, and why provision.md removes it.
UNUSED_WHEN_PUBLIC = {
    "SubnetIds": ("--subnet-ids", "a public cluster uses no subnets"),
    "SecurityGroups": ("--security-groups", "a public RabbitMQ broker uses no security groups"),
}


def remove_hint(label: str, cli: Iterable[str]) -> str:
    """What to remove for an unused field: the option when it came from the command line."""
    if label in cli:
        return f"remove {UNUSED_WHEN_PUBLIC[label][0]} (and {label} from the create-broker request)"
    return f"remove {label} from create-broker.json"


def check(name: str, status: str, detail: str) -> dict[str, str]:
    """One result row."""
    return {"check": name, "status": status, "detail": detail}


def expected_subnet_count(mode: str, az_count: int) -> int:
    """Subnets the deployment mode takes: exactly 1, or for a cluster the recommended one per AZ
    up to 3 (another count is a C1 WARN for a cluster with subnets, a FAIL for a single
    instance)."""
    return 1 if mode == "SINGLE_INSTANCE" else min(3, az_count)


def rule_covers_port(rule: dict[str, Any], port: int) -> bool:
    """True when an ingress rule allows TCP `port`."""
    if rule.get("IpProtocol") == "-1":
        return True
    from_p, to_p = rule.get("FromPort"), rule.get("ToPort")
    if rule.get("IpProtocol") != "tcp" or from_p is None or to_p is None:
        return False
    return bool(from_p <= port <= to_p)


def in_private_space(net: IpNet) -> bool:
    """True when `net` lies inside private, shared, loopback, multicast or reserved space."""
    return any(covers_network(p, net) for p in PRIVATE_NETS)


def is_broad_public(net: IpNet) -> bool:
    """True when `net` is a wide range that is not inside private address space."""
    if net.prefixlen > BROAD_PREFIX[net.version]:
        return False
    return not in_private_space(net)


def covers_network(net: IpNet, vpc: IpNet) -> bool:
    """True when `net` contains the whole of `vpc` (same IP family)."""
    if isinstance(net, ipaddress.IPv4Network) and isinstance(vpc, ipaddress.IPv4Network):
        return net.supernet_of(vpc)
    if isinstance(net, ipaddress.IPv6Network) and isinstance(vpc, ipaddress.IPv6Network):
        return net.supernet_of(vpc)
    return False


def union(nets: Iterable[IpNet]) -> list[IpNet]:
    """The networks merged per IP family (adjacent and overlapping ranges collapsed)."""
    v4: list[ipaddress.IPv4Network] = []
    v6: list[ipaddress.IPv6Network] = []
    for n in nets:
        if isinstance(n, ipaddress.IPv4Network):
            v4.append(n)
        else:
            v6.append(n)
    return [*ipaddress.collapse_addresses(v4), *ipaddress.collapse_addresses(v6)]


def broad_public_union(public: list[tuple[IpNet, str]]) -> str | None:
    """The rules whose public ranges, each narrower than BROAD_PREFIX, together hold at least as
    many addresses as one BROAD_PREFIX range (for example two /9 halves of a /8), or None."""
    for version, bits in ((4, 32), (6, 128)):
        rules = [(n, label) for n, label in public if n.version == version]
        total = sum(n.num_addresses for n in union(n for n, _ in rules))
        if rules and total >= 2 ** (bits - BROAD_PREFIX[version]):
            more = f" and {len(rules) - 3} more" if len(rules) > 3 else ""
            return (
                "; ".join(label for _, label in rules[:3])
                + f"{more} (public ranges that together are as wide as a /{BROAD_PREFIX[version]})"
            )
    return None


def ingress(port: int, sgs: list[dict[str, Any]]) -> dict[str, Any]:
    """What the security groups allow on TCP `port`: the open rule (0.0.0.0/0, ::/0 or a broad
    public range, alone or together), referenced groups, prefix lists, and every other range,
    also merged per IP family."""
    open_rule = sg_ref = other = None
    allowed: list[tuple[IpNet, str]] = []  # every non-open range a rule allows on this port
    public: list[tuple[IpNet, str]] = []  # the allowed ranges outside private address space
    for sg in sgs:
        for rule in sg.get("IpPermissions", []):
            if not rule_covers_port(rule, port):
                continue
            for rng in rule.get("IpRanges", []) + rule.get("Ipv6Ranges", []):
                cidr = rng.get("CidrIp") or rng.get("CidrIpv6") or ""
                if cidr in OPEN_CIDRS:
                    open_rule = f"{sg['GroupId']} allows {cidr}"
                    continue
                try:
                    net = ipaddress.ip_network(cidr, strict=False)  # AWS accepts host bits set
                except ValueError:
                    continue
                if is_broad_public(net):
                    open_rule = open_rule or f"{sg['GroupId']} allows {cidr}"
                    continue
                allowed.append((net, f"{sg['GroupId']} allows {cidr}"))
                if not in_private_space(net):
                    public.append(allowed[-1])
            if rule.get("UserIdGroupPairs"):
                sg_ref = f"{sg['GroupId']} allows port {port} from referenced security groups"
            if rule.get("PrefixListIds"):
                other = f"{sg['GroupId']} allows port {port} through a prefix list"
    return {
        "open_rule": open_rule or broad_public_union(public),
        "sg_ref": sg_ref,
        "other": other,
        "allowed": allowed,
        # a range counts as covered when the union of the allowed ranges holds it whole,
        # however the rules split it
        "merged": union(a for a, _ in allowed),
    }


def allowed_anywhere(port: int, sgs: list[dict[str, Any]]) -> bool:
    """True when some ingress rule allows TCP `port` from some address: an open rule, an address
    range, a referenced security group or a prefix list."""
    ing = ingress(port, sgs)
    return bool(ing["open_rule"] or ing["allowed"] or ing["sg_ref"] or ing["other"])


def host_allowed(my_ip: str | None, merged: list[IpNet]) -> bool:
    """True when this host's IP is inside one of the merged allowed ranges."""
    host = ipaddress.ip_address(my_ip) if my_ip else None
    return host is not None and any(host.version == n.version and host in n for n in merged)


def sg_verdict(
    port: int,
    sgs: list[dict[str, Any]],
    sg_ids: list[str],
    my_ip: str | None,
    vpc_nets: list[IpNet],
    client_nets: list[IpNet] | None = None,
    vpc_known: bool = True,
) -> tuple[dict[str, str], bool]:
    """C3 for one port: the VPC or the client ranges. When they are covered but this host is
    not, or its IP is unknown, host_ingress_check reports the host on its own row.

    Since a check FAILs only on a condition that prevents any use of the broker (anything
    else is a named warning), the row is a FAIL only when no
    rule allows TCP 443 or TCP 5671 from any address (an open rule, a range, a referenced group
    or a prefix list). Rules that allow the port only from ranges that cover neither this host,
    the VPC nor a client range are a WARN naming what is not covered, and so is a port that no
    rule allows from any address while the other required port is allowed from some address:
    that WARN names the traffic the closed port carries (PORT_TRAFFIC).

    Returns the row and whether the unread VPC decided it. With `vpc_known` False
    (describe-vpcs failed, so `vpc_nets` is empty) no detail claims the VPC is not covered, and
    the flag is True only for a WARN that VPC coverage could have turned into a PASS: the
    unrelated-range WARN (case 1), and the unknown-host WARN when no client range is missing.
    run() puts "VPC not checked" in front of those only. The open-to-the-internet, one port
    closed, referenced group or prefix list, IPv6-only and client-range WARNs do not depend on
    the VPC and keep their own text."""
    client_nets = client_nets or []
    ing = ingress(port, sgs)
    open_rule, sg_ref, other = ing["open_rule"], ing["sg_ref"], ing["other"]
    allowed, merged = ing["allowed"], ing["merged"]
    name = f"C3-sg-ingress-{port}"
    if open_rule:
        return (
            check(
                name,
                "WARN",
                f"{open_rule}: open to the internet; scope ingress to the client CIDRs "
                "or security groups instead",
            ),
            False,
        )

    def covered(target: IpNet) -> bool:
        return any(target == n or covers_network(n, target) for n in merged)

    def overlaps(a: IpNet, b: IpNet) -> bool:
        return a.version == b.version and a.overlaps(b)

    host_ok = host_allowed(my_ip, merged)
    targets = [v for v in vpc_nets if covered(v)] + [c for c in client_nets if covered(c)]
    missing = [str(c) for c in client_nets if not covered(c)]
    labels = "; ".join(label for _, label in allowed[:3])
    partial: str | None = None
    if not (host_ok or targets):
        part = [label for a, label in allowed if any(overlaps(a, v) for v in vpc_nets)]
        part_client = [
            f"{label}, part of the client range {c}"
            for a, label in allowed
            for c in client_nets
            if overlaps(a, c)
        ]
        if part:
            partial = f"{part[0]}, part of the VPC"
        elif part_client:
            partial = part_client[0]
    v6_unchecked = next((f"IPv6 {label}" for a, label in allowed if a.version == 6), None)
    unnamed = f"; no rule covers the client range(s) {', '.join(missing)}" if missing else ""
    if host_ok or targets:
        if missing:
            return (
                check(
                    name,
                    "WARN",
                    f"{labels}, but no rule allows TCP {port} from the client range(s) "
                    f"{', '.join(missing)}; add ingress for them"
                    + (
                        ", or verify that the referenced security group or prefix list covers them"
                        if sg_ref or other
                        else ""
                    ),
                ),
                False,
            )
        return check(name, "PASS", labels), False
    if partial:
        return (
            check(
                name,
                "WARN",
                f"{partial}; "
                + (
                    f"no rule covers the client range(s) {', '.join(missing)}"
                    if missing
                    else "verify it covers the client hosts (pass --client-cidr to check a "
                    "client range)"
                )
                + " and verify it covers the host that runs the definitions import",
            ),
            False,
        )
    if sg_ref or other:
        return (
            check(
                name,
                "WARN",
                f"{sg_ref or other}; cannot be resolved statically, so verify that it "
                f"covers this host and the client hosts{unnamed}",
            ),
            False,
        )
    if v6_unchecked:
        return (
            check(
                name,
                "WARN",
                f"{v6_unchecked}; this host has no IPv6 address to check against it, so "
                "verify by hand that the host and the clients can reach the broker over "
                f"IPv6{unnamed}",
            ),
            False,
        )
    if my_ip is None and allowed:  # the ranges it allows may hold this host
        return (
            check(
                name,
                "WARN",
                f"could not determine this host's IP, so host-specific rules for TCP {port} "
                f"cannot be evaluated; verify ingress by hand{unnamed}",
            ),
            not vpc_known and not missing,
        )
    carries = PORT_TRAFFIC[port]
    if not allowed:  # no rule admits the port from any address, so no host is allowed either
        other_port = next(p for p in REQUIRED_PORTS if p != port)
        nowhere = f"no ingress rule on {sg_ids} allows TCP {port} from any address" + (
            f", including the client range(s) {', '.join(missing)}" if missing else ""
        )
        if allowed_anywhere(other_port, sgs):  # the broker is still usable on the other port
            return (
                check(
                    name,
                    "WARN",
                    f"{nowhere}; TCP {other_port} is allowed, so the broker can still be used, "
                    f"but TCP {port}, which carries {carries}, is blocked: add ingress on TCP "
                    f"{port} for the hosts that need it, or confirm that none does",
                ),
                False,
            )
        return (
            check(
                name,
                "FAIL",
                f"{nowhere}, and none allows TCP {other_port} either, so no broker traffic is "
                "left; the definitions import and client traffic will be blocked",
            ),
            False,
        )
    # this host's IP is known and the rules allow the port only from ranges that cover neither
    # this host, the VPC nor a client range: some clients can still connect, so it is a WARN
    vpc = "the VPC" if vpc_known else ""
    named = [f"this host ({my_ip})", *([vpc] if vpc else [])]
    plain = ["this host", *([vpc] if vpc else [])]
    if missing:
        ranges = f"the client range(s) {', '.join(missing)}"
        who, fix = f"{', '.join(named)} or {ranges}", f"{', '.join(plain)} and {ranges}"
    else:
        who, fix = " or ".join(named), " and ".join(plain)
    return (
        check(
            name,
            "WARN",
            f"no ingress rule on {sg_ids} allows TCP {port} from {who}; only other ranges can "
            f"reach it ({labels}). TCP {port} carries {carries}: add ingress for {fix}, or "
            "confirm that they need none",
        ),
        not vpc_known,
    )


def sg_check(
    port: int,
    sgs: list[dict[str, Any]],
    sg_ids: list[str],
    my_ip: str | None,
    vpc_nets: list[IpNet],
    client_nets: list[IpNet] | None = None,
    vpc_known: bool = True,
) -> dict[str, str]:
    """C3 for one port: the row of sg_verdict, without its flag."""
    return sg_verdict(port, sgs, sg_ids, my_ip, vpc_nets, client_nets, vpc_known)[0]


def host_ingress_check(
    sgs: list[dict[str, Any]],
    my_ip: str | None,
    vpc_nets: list[IpNet],
    client_nets: list[IpNet] | None = None,
) -> dict[str, str] | None:
    """C3-host-ingress: the ports whose C3 row passes on the VPC or the client ranges while no
    rule allows this host, or this host's IP is unknown, so no rule can be seen to allow it. Only
    the host that runs the definitions import needs that, so it is a row of its own. None when
    there is nothing to report (the C3 rows already name the host when neither the VPC nor a
    client range is covered: that is a WARN on those
    rows, and a FAIL only when no rule allows TCP 443 or 5671 from any address). Always a WARN:
    a host gap never stops all use of the broker."""
    client_nets = client_nets or []
    gaps, refs = [], False
    for port in REQUIRED_PORTS:
        ing = ingress(port, sgs)
        merged = ing["merged"]
        if ing["open_rule"] or host_allowed(my_ip, merged):
            continue
        covered = [
            t
            for t in (*vpc_nets, *client_nets)
            if any(t == n or covers_network(n, t) for n in merged)
        ]
        if covered:
            gaps.append(str(port))
            refs = refs or bool(ing["sg_ref"] or ing["other"])
    if not gaps:
        return None
    if not my_ip:
        return check(
            "C3-host-ingress",
            "WARN",
            "could not determine this host's IP, so no rule can be seen to allow TCP "
            f"{' and '.join(gaps)} from it; that matters only if this host runs the definitions "
            "import: confirm that a rule covers the host that runs the import, or add ingress for "
            "that host's address"
            + (
                "; or verify that the referenced security group or prefix list covers it"
                if refs
                else ""
            ),
        )
    return check(
        "C3-host-ingress",
        "WARN",
        f"no rule allows TCP {' and '.join(gaps)} from this host ({my_ip}); that matters only if "
        "this host runs the definitions import: add ingress for this host's address, run the "
        "import from a host the rules allow, or confirm that another host runs it"
        + (
            "; or verify that the referenced security group or prefix list covers this host"
            if refs
            else ""
        ),
    )


def public_subnet_check(region: str, vpc_id: str, subs: list[dict[str, Any]]) -> dict[str, str]:
    """C5: subnets that look public (auto-assigned public IPs, or a default route to an internet
    gateway through their own route table or, without one, the VPC's main route table)."""
    name = "C5-subnet-private"
    try:
        tables = aws(
            region, "ec2", "describe-route-tables", "--filters", f"Name=vpc-id,Values={vpc_id}"
        ).get("RouteTables", [])
    except CannotEvaluate as e:
        return check(
            name,
            "WARN",
            f"not checked: could not read the route tables ({_clean(str(e), 160)}); "
            "make sure the subnets are private (no route to an internet gateway)",
        )

    if not tables:  # every VPC has a main route table, so an empty answer is not evidence
        return check(
            name,
            "WARN",
            "not checked: no route tables came back for the VPC; make sure the "
            "subnets are private (no route to an internet gateway)",
        )

    def igw(table: dict[str, Any]) -> tuple[str, str] | None:
        """The (destination, gateway) of an active default or near-default route to an IGW."""
        for r in table.get("Routes", []):
            gw = str(r.get("GatewayId", ""))
            if not gw.startswith("igw-") or r.get("State") == "blackhole":
                continue
            dest = r.get("DestinationCidrBlock") or r.get("DestinationIpv6CidrBlock") or ""
            try:
                if (
                    ipaddress.ip_network(dest, strict=False).prefixlen <= 1
                ):  # 0.0.0.0/0, ::/0, split /1
                    return dest, gw
            except ValueError:
                continue
        return None

    def live(a: dict[str, Any]) -> bool:
        return a.get("AssociationState", {}).get("State", "associated") == "associated"

    main = next(
        (t for t in tables if any(a.get("Main") and live(a) for a in t.get("Associations", []))),
        None,
    )
    by_subnet = {
        a["SubnetId"]: t
        for t in tables
        for a in t.get("Associations", [])
        if a.get("SubnetId") and live(a)
    }
    reasons, unread = [], []
    for sub in subs:
        sid, why = sub["SubnetId"], []
        if sub.get("MapPublicIpOnLaunch"):
            why.append("auto-assigns public IP addresses")
        table = by_subnet.get(sid) or main
        if table is None:
            unread.append(sid)
        route = igw(table or {})
        if route:
            why.append(f"routes {route[0]} to internet gateway {route[1]}")
        if why:
            reasons.append(f"{sid} {' and '.join(why)}")
    # neither its own route table nor a live main one came back: its routes are unknown
    note = (
        f"routes not checked for {', '.join(unread)}: no route table that applies came back; "
        "make sure the subnets are private (no route to an internet gateway)"
        if unread
        else ""
    )
    if not reasons:
        if note:
            return check(name, "WARN", note)
        return check(
            name, "PASS", "no subnet auto-assigns public IPs or routes to an internet gateway"
        )
    return check(
        name,
        "WARN",
        f"{'; '.join(reasons)}. These look like public subnets (default-VPC subnets are). The broker "
        "is created with PubliclyAccessible false, so it gets no public endpoint, but a private broker "
        "belongs in private subnets: ones with no route to an internet gateway, reached by the clients "
        "through the VPC, peering, VPN or Direct Connect. Choose private subnets (one per Availability "
        "Zone) and re-run, or confirm at the broker-creation gate that these subnets are intended"
        + (f"; {note}" if note else ""),
    )


def _split(cell: IpNet, inner: IpNet) -> list[IpNet]:
    """`cell` without `inner` (inner lies inside cell, same family)."""
    if isinstance(cell, ipaddress.IPv4Network) and isinstance(inner, ipaddress.IPv4Network):
        return list(cell.address_exclude(inner))
    if isinstance(cell, ipaddress.IPv6Network) and isinstance(inner, ipaddress.IPv6Network):
        return list(cell.address_exclude(inner))
    return [cell]


def _outside(target: IpNet, holes: list[IpNet]) -> list[IpNet]:
    """The parts of `target` outside every network in `holes`."""
    parts = [target]
    for h in holes:
        parts = [
            p
            for n in parts
            for p in (_split(n, h) if covers_network(n, h) else [] if covers_network(h, n) else [n])
        ]
    return parts


def nacl_denied(
    entries: list[dict[str, Any]], egress: bool, target: IpNet, lo: int, hi: int
) -> list[tuple[IpNet, int, int]]:
    """The parts (range, first port, last port) of TCP traffic between `target` and ports lo-hi
    that the network ACL denies. Rules are taken in RuleNumber order and the first match
    decides; what no rule matches is denied (the * rule)."""
    cells = [(target, lo, hi)]
    denied: list[tuple[IpNet, int, int]] = []
    rules = [e for e in entries if bool(e.get("Egress")) == egress]
    for e in sorted(rules, key=lambda e: int(e.get("RuleNumber", 32767))):
        proto = str(e.get("Protocol"))
        if proto not in ("-1", "6"):
            continue
        try:
            net = ipaddress.ip_network(
                e.get("CidrBlock") or e.get("Ipv6CidrBlock") or "", strict=False
            )
        except ValueError:
            continue
        pr = (e.get("PortRange") or {}) if proto == "6" else {}
        plo, phi = int(pr.get("From", 0)), int(pr.get("To", 65535))
        rest = []
        for cell, clo, chi in cells:
            mlo, mhi = max(clo, plo), min(chi, phi)
            if mlo > mhi or cell.version != net.version or not cell.overlaps(net):
                rest.append((cell, clo, chi))
                continue
            inner = cell if covers_network(net, cell) else net
            if e.get("RuleAction") != "allow":
                denied.append((inner, mlo, mhi))
            rest += [(n, clo, chi) for n in (_split(cell, inner) if inner != cell else [])]
            rest += [(inner, clo, mlo - 1)] if clo < mlo else []
            rest += [(inner, mhi + 1, chi)] if mhi < chi else []
        cells = rest
    return denied + cells


def _merged(cells: list[tuple[IpNet, int, int]]) -> list[IpNet]:
    """The address ranges of `cells`, collapsed (IPv4 first)."""
    return union([c[0] for c in cells])


def _ranges(cells: list[tuple[IpNet, int, int]]) -> str:
    """Every denied range, collapsed."""
    return ", ".join(str(n) for n in _merged(cells))


def _subnet_nets(sub: dict[str, Any]) -> list[IpNet]:
    """The subnet's own IPv4 and associated IPv6 CIDRs."""
    cidrs = [sub.get("CidrBlock") or ""] + [
        a.get("Ipv6CidrBlock") or ""
        for a in sub.get("Ipv6CidrBlockAssociationSet") or []
        if a.get("Ipv6CidrBlockState", {}).get("State") in (None, "associated")
    ]
    nets: list[IpNet] = []
    for c in cidrs:
        try:
            nets.append(ipaddress.ip_network(c, strict=False))
        except ValueError:
            continue
    return nets


def _families(subs: list[dict[str, Any]]) -> set[int] | None:
    """The IP versions of the broker subnets' ranges, or None when the records give none."""
    return {n.version for sub in subs for n in _subnet_nets(sub)} or None


def _nacl_targets(
    subs: list[dict[str, Any]],
    vpc_nets: list[IpNet],
    client_nets: list[IpNet],
    my_ip: str | None,
) -> tuple[list[tuple[IpNet, str]], list[str]]:
    """The ranges C6 checks, each with how a block counts, and notes on ranges it cannot check.

    "client" (a --client-cidr), "hard" (this host inside the VPC) and "vpc" (the VPC IPv4
    CIDRs, taken together, as the default client range when no --client-cidr is given) can
    FAIL: nacl_check makes a block a FAIL only when, in every broker subnet, each address has
    both 443 and 5671 in, or all of 32768-65535 out, denied, and every such target is stopped
    so, else a WARN. "warn" never FAILs: this host outside the VPC (its IP
    is a guess behind NAT or VPN), the VPC IPv6 CIDRs (no source says the broker serves IPv6
    clients unless the user names an IPv6 client range), and IPv6 ranges when the subnet
    records do not give their families. A repeated range is checked once, as the kind that can
    FAIL.
    A range of a family the broker subnets do not have is not checked."""
    fams = _families(subs)
    notes = []
    targets: list[tuple[IpNet, str]] = []
    for c in client_nets:
        if fams is not None and c.version not in fams:
            notes.append(
                f"not checked for {c}: the broker subnets have no IPv{c.version} range, so "
                "these clients cannot reach the broker over it"
            )
        else:
            targets.append((c, "client"))
    if my_ip:
        ip = ipaddress.ip_address(my_ip)
        # a broker subnet lies in the VPC, which matters when the VPC CIDRs are unknown
        inside = any(ip in v for v in vpc_nets) or any(
            ip in n for sub in subs for n in _subnet_nets(sub)
        )
        targets.append((ipaddress.ip_network(my_ip), "hard" if inside else "warn"))
    if not client_nets:
        targets += [(v, "vpc" if v.version == 4 else "warn") for v in vpc_nets]
    if fams is None:
        targets = [(t, "warn" if t.version == 6 else kind) for t, kind in targets]
    else:
        targets = [(t, kind) for t, kind in targets if t.version in fams]
    # one entry per range (a repeated --client-cidr, or one equal to this host's address),
    # keeping the kind that can FAIL
    unique: dict[str, tuple[IpNet, str]] = {}
    for t, kind in targets:
        if str(t) not in unique or unique[str(t)][1] == "warn":
            unique[str(t)] = (t, kind)
    return list(unique.values()), notes


def _ports(cells: list[tuple[IpNet, int, int]]) -> str:
    """The port ranges of `cells`, merged, such as "32768-39999, 60000-65535"."""
    spans: list[list[int]] = []
    for lo, hi in sorted((c[1], c[2]) for c in cells):
        if spans and lo <= spans[-1][1] + 1:
            spans[-1][1] = max(spans[-1][1], hi)
        else:
            spans.append([lo, hi])
    return ", ".join(f"{lo}-{hi}" if lo != hi else str(lo) for lo, hi in spans)


def _clip(cells: list[tuple[IpNet, int, int]], lo: int, hi: int) -> list[tuple[IpNet, int, int]]:
    """The parts of `cells` within ports lo-hi."""
    return [(n, max(a, lo), min(b, hi)) for n, a, b in cells if a <= hi and b >= lo]


def _atoms(cells: list[tuple[IpNet, int, int]]) -> dict[IpNet, list[tuple[IpNet, int, int]]]:
    """The addresses of `cells` as disjoint blocks, each with its (block, first port, last port)
    cells."""
    blocks: dict[IpNet, list[IpNet]] = {}  # each cell's network as disjoint address blocks
    for n in sorted({c[0] for c in cells}, key=lambda n: n.prefixlen, reverse=True):
        inner = [m for m in blocks if covers_network(n, m)]
        blocks[n] = list(dict.fromkeys(a for m in inner for a in blocks[m])) + _outside(n, inner)
    spans: dict[IpNet, list[tuple[IpNet, int, int]]] = {}
    for n, lo, hi in cells:
        for a in blocks[n]:
            spans.setdefault(a, []).append((a, lo, hi))
    return spans


def _port_groups(cells: list[tuple[IpNet, int, int]]) -> list[tuple[str, str]]:
    """The cells as (merged port spans, the address ranges denied exactly those ports), so a
    detail never says a port is blocked for an address that keeps it."""
    groups: dict[str, list[IpNet]] = {}
    for a, cs in _atoms(cells).items():
        groups.setdefault(_ports(cs), []).append(a)
    return [(ports, ", ".join(str(n) for n in union(nets))) for ports, nets in groups.items()]


def _intersect(a: list[IpNet], b: list[IpNet]) -> list[IpNet]:
    """The addresses in both `a` and `b` (CIDRs are nested or disjoint)."""
    return [y if covers_network(x, y) else x for x in a for y in b if x.overlaps(y)]


def _no_broker_traffic(entries: list[dict[str, Any]], t: IpNet) -> bool:
    """True when the ACL's rules alone leave no address of `t` any broker traffic: for each
    address, both TCP 443 and 5671 in are denied, or every return port 32768-65535 out is."""
    inbound = [union(c[0] for c in nacl_denied(entries, False, t, p, p)) for p in REQUIRED_PORTS]
    both = inbound[0]
    for nets in inbound[1:]:
        both = _intersect(both, nets)
    replies = _clip(nacl_denied(entries, True, t, *EPHEMERAL), *EPHEMERAL)
    full = f"{EPHEMERAL[0]}-{EPHEMERAL[1]}"
    no_replies = [a for a, cs in _atoms(replies).items() if _ports(cs) == full]
    return any(covers_network(n, t) for n in union(both + no_replies))


def _nacl_blocks(
    acl_id: str, entries: list[dict[str, Any]], t: IpNet, own: list[IpNet]
) -> list[tuple[str, bool]]:
    """What the ACL blocks for `t`, outside the subnet's own ranges: (the message, whether it
    can be part of a FAIL). A block of only the low return ports 1024-32767 never is."""
    blocks = []
    for port in REQUIRED_PORTS:
        d = _crossing(nacl_denied(entries, False, t, port, port), own)
        if d:
            blocks.append((f"{acl_id} denies inbound TCP {port} from {_ranges(d)}", True))
    out = _crossing(nacl_denied(entries, True, t, EPHEMERAL_LOW[0], EPHEMERAL[1]), own)
    d = _clip(out, *EPHEMERAL)
    if d:
        msg = f"{acl_id} denies outbound TCP " + " and ".join(
            f"{ports} (return traffic) to {ranges}" for ports, ranges in _port_groups(d)
        )
        blocks.append((msg, True))
    d = _clip(out, *EPHEMERAL_LOW)
    if d:
        low = f"{EPHEMERAL_LOW[0]}-{EPHEMERAL_LOW[1]}"
        groups = _port_groups(d)
        if len(groups) == 1:
            ports, ranges = groups[0]
            where = ranges + ", which clients behind a NAT gateway, Lambda or a load balancer use"
            where += f" (blocked: {ports})" if ports != low else ""
        else:
            where = " and ".join(
                ranges + (f" (blocked: {ports})" if ports != low else "")
                for ports, ranges in groups
            )
            where += ", which clients behind a NAT gateway, Lambda or a load balancer use"
        blocks.append((f"{acl_id} denies outbound TCP in {low} to {where}", False))
    return blocks


def _crossing(
    cells: list[tuple[IpNet, int, int]], own: list[IpNet]
) -> list[tuple[IpNet, int, int]]:
    """The cells with an address outside the subnet's own ranges: a network ACL does not filter
    traffic within its subnet."""
    return [c for c in cells if _outside(c[0], own)]


def nacl_check(
    region: str,
    vpc_id: str,
    subs: list[dict[str, Any]],
    vpc_nets: list[IpNet],
    client_nets: list[IpNet],
    my_ip: str | None,
    vpc_error: str = "",
    vpc_fix: str = GRANT_VPCS,
) -> dict[str, str]:
    """C6: the subnets' network ACLs let the broker ports in and their return traffic out.

    Since a check FAILs only on a condition that prevents any use of the broker (anything else
    is a named warning), C6 is a FAIL only when NO checked target
    has usable broker traffic: every FAIL-capable target (each --client-cidr range and this
    host inside the VPC or, without --client-cidr, the whole VPC IPv4 range and this host inside
    it) is stopped, each by the per-address, every-broker-subnet test. A target inside a broker
    subnet always gets through. While one of them gets through, the blocks of the others are
    WARNs, and the detail names the targets left with no broker traffic. `vpc_error` says why
    the VPC CIDRs are unknown (describe-vpcs failed): without --client-cidr the VPC is then a
    "not checked" WARN, and this host counts as inside the VPC only in a broker subnet. A
    known host in no broker subnet may then be in the VPC or not, so C6 does not FAIL on the
    other targets alone: that is a WARN saying describe-vpcs failed."""
    name = "C6-subnet-nacl"
    try:
        acls = aws(
            region, "ec2", "describe-network-acls", "--filters", f"Name=vpc-id,Values={vpc_id}"
        ).get("NetworkAcls", [])
    except CannotEvaluate as e:
        return check(
            name,
            "WARN",
            f"not checked: could not read the network ACLs ({_clean(str(e), 160)}); make sure "
            "they allow TCP 443 and 5671 in and TCP 1024-65535 out for the clients",
        )
    by_subnet = {
        a["SubnetId"]: acl for acl in acls for a in acl.get("Associations", []) if a.get("SubnetId")
    }
    default = next((acl for acl in acls if acl.get("IsDefault")), None)
    targets, notes = _nacl_targets(subs, vpc_nets, client_nets, my_ip)
    # dicts keep the order and drop repeats (subnets that share one ACL)
    fails: dict[str, None] = {}
    warns: dict[str, None] = dict.fromkeys(notes)
    checked: dict[str, None] = {}
    within: dict[str, None] = {}  # ranges inside a broker subnet, which its ACL does not filter
    evaluated = False  # at least one broker subnet had a network ACL to evaluate
    # A FAIL needs EVERY FAIL-capable group (a --client-cidr, this host inside the VPC, or all
    # the VPC IPv4 CIDRs together) left with no usable broker traffic by the ACL of
    # EVERY broker subnet: for each address, both 443 and 5671 in denied, or all of
    # 32768-65535 out. A subnet that lets it through still serves it; one without its IP
    # version offers no way.
    pending: dict[str, list[str]] = {}  # message -> the FAIL-capable groups it belongs to
    stopped: dict[str, int] = {}  # group -> subnets whose ACL leaves it no broker traffic
    absent: dict[str, int] = {}  # group -> subnets without its IP version
    bypass: dict[str, list[str]] = {}  # group -> broker subnets it lies inside, unfiltered
    for sub in subs:
        acl = by_subnet.get(sub["SubnetId"]) or default
        if acl is None:
            warns[f"no network ACL came back for {sub['SubnetId']}"] = None
            continue
        evaluated = True
        acl_id = str(acl.get("NetworkAclId"))
        entries = acl.get("Entries", [])
        own = _subnet_nets(sub)
        through: set[str] = set()  # groups inside this subnet: its ACL does not filter them
        lacking: set[str] = set()
        seen: set[str] = set()  # FAIL-capable groups checked against this ACL
        alive: set[str] = set()  # ... with a target it leaves some broker traffic
        for t, kind in targets:
            group = "vpc" if kind == "vpc" else str(t)
            parts = _outside(t, own)
            if not parts:
                within[str(t)] = None
                through.add(group)
                own_cidrs = ", ".join(str(n) for n in own)
                bypass.setdefault(group, []).append(f"{sub['SubnetId']} ({own_cidrs})")
                continue
            if own and t.version not in {n.version for n in own}:
                lacking.add(group)
                continue  # an IP version the subnet does not have
            checked[str(t)] = None
            can_fail = kind in ("hard", "client", "vpc")
            for msg, part in _nacl_blocks(acl_id, entries, t, own):
                pending.setdefault(msg, []).extend([group] if can_fail and part else [])
            if can_fail:
                seen.add(group)
                if not _no_broker_traffic(entries, t):
                    alive.add(group)
        for group in seen - alive - through:
            stopped[group] = stopped.get(group, 0) + 1
        for group in lacking - seen - through:
            absent[group] = absent.get(group, 0) + 1
    # a FAIL only when every FAIL-capable target is left with no broker traffic
    kinds = {
        ("vpc" if kind == "vpc" else str(t)): kind
        for t, kind in targets
        if kind in ("hard", "client", "vpc")
    }
    dead = [g for g in kinds if stopped.get(g, 0) + absent.get(g, 0) == len(subs)]
    none_left = bool(kinds) and len(dead) == len(kinds)
    # describe-vpcs failed and this host, known but in no broker subnet, may be in the VPC (a
    # target that gets through) or not: a FAIL must not rest on data that was not read
    host_net = str(ipaddress.ip_network(my_ip)) if my_ip else ""
    host_unsure = bool(vpc_error) and any(
        str(t) == host_net and kind == "warn" for t, kind in targets
    )
    unsure = none_left and host_unsure
    none_left = none_left and not unsure
    for msg, groups in pending.items():
        fail = none_left and any(g in dead for g in groups)
        (fails if fail else warns)[msg] = None

    def label(g: str) -> str:
        if kinds[g] == "vpc":
            v4 = ", ".join(str(v) for v in vpc_nets if v.version == 4)
            return f"the VPC IPv4 range ({v4})"
        return f"this host ({my_ip})" if kinds[g] == "hard" else f"the client range {g}"

    def and_list(items: list[str]) -> str:
        return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"

    if unsure:
        warns[
            f"no broker traffic is left for {and_list([label(g) for g in dead])} (every broker "
            f"subnet's network ACL stops it), but whether this host ({my_ip}) is in the VPC, "
            "and so a target that may get through, was not checked because describe-vpcs "
            f"failed: {vpc_error}. So this is a WARN, not a FAIL; to settle it, {vpc_fix}. "
            "Otherwise add network ACL rules for the blocked ranges, or confirm that they need "
            "no access"
        ] = None
    elif dead and not none_left:
        left = [label(g) for g in kinds if g not in dead]
        warns[
            f"no broker traffic is left for {and_list([label(g) for g in dead])} (every broker "
            f"subnet's network ACL stops it), but {and_list(left)} still "
            f"{'gets' if len(left) == 1 else 'get'} through, so this is a WARN, not a FAIL; "
            "add network ACL rules for the blocked ranges, or confirm that they need no access"
        ] = None
    if vpc_error and not client_nets:
        warns[
            f"not checked for the VPC: {vpc_error}; pass the clients' ranges with "
            f"--client-cidr, or {vpc_fix}"
        ] = None
    # this host gets through only because it lies in a broker subnet, whose ACL does not filter
    # traffic within it: a WARN must say that this says nothing about clients elsewhere
    host = next((g for g, kind in kinds.items() if kind == "hard"), None)
    if (
        host
        and bypass.get(host)
        and stopped.get(host, 0) + absent.get(host, 0) + len(bypass[host]) == len(subs)
        and (warns or dead)
    ):
        warns[
            f"this host ({my_ip}) gets through only because it is inside broker subnet "
            f"{' and '.join(bypass[host])}: this host's own subnet bypasses the network ACL, so "
            "this result says nothing about clients elsewhere"
        ] = None
    inside = [t for t in within if t not in checked]
    if evaluated and not (checked or inside) and not (vpc_error and not client_nets):
        warns[
            "not checked: no client range of the broker subnets' IP version to check"
            + ("" if client_nets else "; pass the clients' ranges with --client-cidr")
        ] = None
    warns = {w: None for w in warns if w not in fails}  # a message that is a FAIL once is a FAIL
    if not (fails or warns):
        passed = []
        if checked:
            passed.append(
                "the network ACLs allow TCP 443 and 5671 in and the return traffic out for "
                + ", ".join(checked)
            )
        if inside:
            passed.append(
                f"no network ACL applies to {', '.join(inside)}: inside the broker subnet, "
                "whose ACL does not filter traffic within it"
            )
        return check(name, "PASS", "; ".join(passed))
    return check(
        name,
        "FAIL" if fails else "WARN",
        "; ".join([*fails, *warns])
        + ". Network ACLs are stateless: allow TCP 443 and 5671 in from the clients and TCP "
        "1024-65535 out to them (32768-65535 at least), in rules numbered before any deny",
    )


def run(
    subnet_ids: list[str],
    sg_ids: list[str],
    mode: str,
    public: bool,
    region: str,
    client_nets: list[IpNet] | None = None,
    cli: Iterable[str] = (),
) -> list[dict[str, str]]:
    """Run C1-C6 and return the result rows. Raises CannotEvaluate. `cli` names the fields
    (SubnetIds, SecurityGroups) that came from command-line options, for the advice text."""
    if public:  # no security groups; a cluster no subnets, a single instance exactly one
        detail = (
            "the broker will be publicly accessible; prefer a private broker unless the user "
            "explicitly chose public access. Public RabbitMQ brokers do not use security "
            "groups, and a public cluster uses no subnets (a single instance takes its one "
            "subnet), so no subnet or ingress check applies; only the broker's own "
            "authentication protects it"
        )
        leftover = [("SecurityGroups", sg_ids or [])]
        if mode == "CLUSTER_MULTI_AZ":
            leftover.insert(0, ("SubnetIds", subnet_ids or []))
        for label, ids in leftover:
            if ids:  # well formed (validate_inputs), but unused: CreateBroker should not get them
                detail += (
                    f". {label} still lists {', '.join(ids)}; {remove_hint(label, cli)} before "
                    f"create-broker: {UNUSED_WHEN_PUBLIC[label][1]}"
                )
        return [check("C4-host-reachability", "WARN", detail)]
    results = []
    subs = aws(region, "ec2", "describe-subnets", "--subnet-ids", *subnet_ids).get("Subnets", [])
    if len(subs) != len(subnet_ids) or any(
        "VpcId" not in s or "AvailabilityZone" not in s for s in subs
    ):
        raise CannotEvaluate("describe-subnets returned incomplete subnet records")
    for s in subs:
        # the id goes into `--filters Name=vpc-id,Values=<id>` (C5, C6), where a comma, a space
        # or a newline would change the filter: never pass one that is not a VPC id
        if not isinstance(s["VpcId"], str) or not VPC_RE.fullmatch(s["VpcId"]):
            raise CannotEvaluate(
                "describe-subnets returned a VpcId that is not a well-formed VPC id "
                f"({_clean(repr(s['VpcId']), 60)}) for {_clean(str(s.get('SubnetId')), 40)}"
            )
    vpcs = sorted({s["VpcId"] for s in subs})
    azs = [s["AvailabilityZone"] for s in subs]
    problems = []
    if len(vpcs) != 1:
        problems.append(f"subnets span {len(vpcs)} VPCs: {vpcs}")
    elif len(set(azs)) != len(azs):
        problems.append(f"duplicate AZs {azs}; each subnet must be in a different AZ")
    full = []
    for s in subs:
        # the count is of free IPv4 addresses: an IPv6-only subnet has none to count
        if "AvailableIpAddressCount" not in s or s.get("Ipv6Native") or not s.get("CidrBlock"):
            continue
        n = s["AvailableIpAddressCount"]
        if type(n) is not int:  # not a bool, a float or null
            raise CannotEvaluate(
                "describe-subnets returned a non-integer AvailableIpAddressCount for "
                f"{_clean(str(s.get('SubnetId')), 40)}"
            )
        if n < MIN_FREE_IPS:
            full.append(f"{s['SubnetId']} ({n} free)")
    if full:
        # with duplicate AZs, "in the same Availability Zone" would contradict that advice
        where = "" if len(set(azs)) != len(azs) else " in the same Availability Zone"
        problems.append(
            f"not enough free IPv4 addresses in {', '.join(full)}: the broker needs at least "
            f"{MIN_FREE_IPS} in each of its subnets for its network interface; free some, or "
            f"choose another subnet{where}, then re-run"
        )
    if len(problems) > 1:
        detail = " ".join(f"({i}) {p}." for i, p in enumerate(problems, 1))
    else:
        detail = problems[0] if problems else ""
    results.append(
        check("C2-subnet-consistency", "FAIL", detail)
        if problems
        else check("C2-subnet-consistency", "PASS", f"vpc={vpcs[0]} azs={azs}")
    )

    try:
        az_count: int | None = len(
            aws(
                region,
                "ec2",
                "describe-availability-zones",
                "--filters",
                "Name=state,Values=available",
                "Name=zone-type,Values=availability-zone",
            ).get("AvailabilityZones", [])
        )
        az_error = ""
    except AwsCallFailed as e:  # a WARN on the checks that need it, not exit 3
        if credential_error(e):
            raise
        az_count = None
        az_error = f"could not read the Availability Zones ({_clean(str(e), 160)})"
        az_fix = (
            f"{TOKEN_CAUSE}: {REFRESH}"
            if token_error(e)
            else "grant ec2:DescribeAvailabilityZones and run again, or confirm the count by hand"
        )
    if az_count == 0:  # no AZ to count against: "not checked", as for a failed call
        az_count, az_error = None, "describe-availability-zones listed no available AZ"
        az_fix = "check the Region, and run again or confirm the count by hand"
    n = len(subnet_ids)
    if n == 0 and mode != "SINGLE_INSTANCE":  # wrong in any region: CreateBroker needs one
        results.append(
            check(
                "C1-subnet-cardinality",
                "FAIL",
                f"{mode} has no subnet; a private cluster needs at least one, and the "
                "recommended layout is one subnet per Availability Zone, up to 3",
            )
        )
    elif az_count is None and mode != "SINGLE_INSTANCE":  # a single instance needs 1 whatever
        results.append(
            check(
                "C1-subnet-cardinality",
                "WARN",
                f"not checked: {az_error}, so the subnet count for {mode} could not be checked "
                "against the recommended one subnet per Availability Zone, up to 3 (3, or 2 in "
                f"a 2-AZ region; got {n}; another count is a WARN, not a FAIL); {az_fix}",
            )
        )
    else:
        expected = expected_subnet_count(mode, az_count or 1)
        in_region = f"in {region} ({az_count} AZs)" if az_count else f"in {region}"
        if n != expected and mode == "SINGLE_INSTANCE":
            results.append(
                check(
                    "C1-subnet-cardinality",
                    "FAIL",
                    f"{mode} {in_region} needs {expected} subnet(s), got {n}",
                )
            )
        elif n != expected:  # a WARN (CreateBroker needs at least one subnet)
            if n < expected:
                why = (
                    "Amazon MQ accepts it (CreateBroker needs at least one subnet for a private "
                    "cluster), but the recommended layout is one subnet per Availability Zone, "
                    "up to 3; with fewer, the client-facing VPC endpoint ENIs sit in fewer "
                    "Availability Zones than that recommended layout; add subnets in other "
                    "Availability Zones, or keep this layout knowingly"
                )
            else:  # the reference sets no upper limit
                why = (
                    "no AWS page says what a subnet past the recommended count adds; the recommended "
                    "layout is one subnet per Availability Zone, up to 3; remove subnets down to "
                    f"{expected}, or keep this layout knowingly"
                )
            results.append(
                check(
                    "C1-subnet-cardinality",
                    "WARN",
                    f"{mode} {in_region} has {n} subnet(s), not the recommended {expected}: "
                    f"{why}",
                )
            )
        elif az_count is None:
            results.append(check("C1-subnet-cardinality", "PASS", f"{n} subnet(s) for {mode}"))
        else:
            results.append(
                check(
                    "C1-subnet-cardinality",
                    "PASS",
                    f"{n} subnet(s) for {mode} in a {az_count}-AZ region",
                )
            )

    vpc_nets: list[IpNet] = []
    vpc_error = ""  # why the VPC CIDRs are unknown, when describe-vpcs failed
    vpc_fix = GRANT_VPCS  # the Gate 2 option for the rows that needed them
    vpc: dict[str, Any] | None = None
    if len(vpcs) == 1:
        try:
            vpc = aws(region, "ec2", "describe-vpcs", "--vpc-ids", vpcs[0]).get("Vpcs", [{}])[0]
        except AwsCallFailed as e:  # "not checked" WARNs, not exit 3
            if credential_error(e):
                raise
            vpc_error = f"could not read the VPC CIDRs ({_clean(str(e), 160)})"
            if token_error(e):
                vpc_error += f": {TOKEN_CAUSE}"
                vpc_fix = REFRESH
    if vpc is not None:
        cidrs = [
            a["CidrBlock"]
            for a in vpc.get("CidrBlockAssociationSet", [])
            if a.get("CidrBlockState", {}).get("State") in (None, "associated")
        ] or [vpc.get("CidrBlock", "")]
        cidrs += [
            a["Ipv6CidrBlock"]
            for a in vpc.get("Ipv6CidrBlockAssociationSet", [])
            if a.get("Ipv6CidrBlockState", {}).get("State") in (None, "associated")
        ]
        vpc_nets = [ipaddress.ip_network(c) for c in cidrs if c]
    my_ip = host_ip()
    sgs = aws(region, "ec2", "describe-security-groups", "--group-ids", *sg_ids).get(
        "SecurityGroups", []
    )
    if {g.get("GroupId") for g in sgs} != set(sg_ids) or any("VpcId" not in g for g in sgs):
        raise CannotEvaluate("describe-security-groups returned incomplete security-group records")
    if len(vpcs) == 1:
        foreign = [f"{g['GroupId']} ({g['VpcId']})" for g in sgs if g["VpcId"] != vpcs[0]]
        if foreign:
            results.append(
                check(
                    "C2-sg-vpc",
                    "FAIL",
                    f"security groups not in the subnets' VPC {vpcs[0]}: "
                    f"{', '.join(foreign)}; CreateBroker will reject them",
                )
            )
        else:
            results.append(check("C2-sg-vpc", "PASS", f"all security groups are in {vpcs[0]}"))
    if len(vpcs) == 1:
        for port in REQUIRED_PORTS:
            row, vpc_decides = sg_verdict(
                port, sgs, sg_ids, my_ip, vpc_nets, client_nets, not vpc_error
            )
            # without the VPC CIDRs a PASS (this host or every client range covered) and a FAIL
            # (no rule allows 443 or 5671 from any address) still hold; only a WARN that VPC
            # coverage could have made a PASS (sg_verdict's flag) says the VPC was not checked
            if vpc_decides:
                row["detail"] = (
                    f"VPC not checked: {vpc_error}, so no rule was checked against the VPC "
                    f"({vpc_fix}); {row['detail']}"
                )
            results.append(row)
        host_row = host_ingress_check(sgs, my_ip, vpc_nets, client_nets)
        if host_row:
            results.append(host_row)
    else:  # ingress is relative to one VPC; C2 already reports the real cause
        results.extend(
            check(
                f"C3-sg-ingress-{port}",
                "WARN",
                "not evaluated: the subnets span more than one VPC "
                "(see C2-subnet-consistency); fix the subnets, then re-run",
            )
            for port in REQUIRED_PORTS
        )

    if vpc_nets:
        cidr_list = ", ".join(str(v) for v in vpc_nets)
        if my_ip is None:
            results.append(
                check(
                    "C4-host-reachability",
                    "WARN",
                    "could not determine this host's IP; verify that it can reach the VPC before "
                    "creating a private broker",
                )
            )
        elif any(ipaddress.ip_address(my_ip) in v for v in vpc_nets):
            results.append(
                check(
                    "C4-host-reachability",
                    "PASS",
                    f"host {my_ip} is inside VPC CIDR(s) {cidr_list} (heuristic: an overlapping private "
                    "range elsewhere would also match)",
                )
            )
        else:
            results.append(
                check(
                    "C4-host-reachability",
                    "WARN",
                    f"the broker will be private and host {my_ip} is not inside VPC CIDR(s) {cidr_list}. "
                    "VPN, Direct Connect or peering can still reach it; if no such path exists, run the "
                    "definitions import from a host inside the VPC",
                )
            )
    elif vpc_error:
        results.append(
            check(
                "C4-host-reachability",
                "WARN",
                f"not checked: {vpc_error}, so reachability of a private broker from this host "
                f"was not evaluated; {vpc_fix}",
            )
        )
    else:
        results.append(
            check(
                "C4-host-reachability",
                "WARN",
                "could not determine the VPC CIDRs, so reachability of a private broker from "
                "this host was not evaluated; verify connectivity by hand",
            )
        )
    if len(vpcs) == 1:
        results.append(public_subnet_check(region, vpcs[0], subs))
        results.append(
            nacl_check(
                region, vpcs[0], subs, vpc_nets, client_nets or [], my_ip, vpc_error, vpc_fix
            )
        )
    return results


def load_create_broker(path: str) -> dict[str, Any]:
    """Read create-broker.json with a size cap. Raises CannotEvaluate."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    except OSError as e:
        raise CannotEvaluate(f"cannot read {path}: {e.strerror}") from e
    if len(data) > MAX_INPUT_BYTES:
        raise CannotEvaluate(f"create-broker.json too large (limit {MAX_INPUT_BYTES} bytes)")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise CannotEvaluate(f"create-broker.json is not valid JSON: {e}") from e
    if not isinstance(doc, dict):
        raise CannotEvaluate("create-broker.json must be a JSON object")
    return doc


def validate_inputs(
    subnet_ids: Any,
    sg_ids: Any,
    mode: Any,
    region: str,
    need_ids: bool = True,
    cli: Iterable[str] = (),
) -> None:
    """Refuse placeholders and malformed values before any AWS call. Raises CannotEvaluate.
    With need_ids False (a public broker), missing security-group IDs are accepted, and missing
    subnet IDs for a cluster; a public SINGLE_INSTANCE broker needs exactly one subnet ID.
    `cli` names the fields that came from command-line options, for the advice text."""
    if not REGION_RE.fullmatch(region or ""):
        raise CannotEvaluate("--region must look like us-east-1")
    if mode not in MODES:
        raise CannotEvaluate(f"DeploymentMode must be one of {MODES} for a RabbitMQ broker")
    # what a public broker does not use, so provision.md has the user remove it
    cluster = mode == "CLUSTER_MULTI_AZ"
    for label, ids, rx, unused in (
        ("SubnetIds", subnet_ids, SUBNET_RE, cluster),
        ("SecurityGroups", sg_ids, SG_RE, True),
    ):
        if not need_ids and not ids:
            continue
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise CannotEvaluate(f"{label} must be a non-empty list of IDs")
        if any(m in i for i in ids for m in PLACEHOLDER_MARKERS):
            fix = (
                f"{remove_hint(label, cli)}: {UNUSED_WHEN_PUBLIC[label][1]}"
                if unused and not need_ids
                else "replace them with real IDs first"
            )
            raise CannotEvaluate(f"{label} still contains placeholders; {fix}")
        bad = [i for i in ids if not rx.fullmatch(i)]
        if bad:
            raise CannotEvaluate(f"{label} has malformed IDs: {[_clean(b, 60) for b in bad]}")
    if not need_ids and mode == "SINGLE_INSTANCE" and len(subnet_ids or []) != 1:
        raise CannotEvaluate(
            "a public SINGLE_INSTANCE broker needs exactly one subnet ID in SubnetIds "
            "(CreateBroker: a single instance requires one subnet); a public cluster needs none"
        )


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns the process exit code."""
    ap = Parser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--create-broker-json",
        help="read SubnetIds, SecurityGroups, DeploymentMode and PubliclyAccessible from this file",
    )
    ap.add_argument("--subnet-ids", nargs="+", default=None)
    ap.add_argument("--security-groups", nargs="+", default=None)
    ap.add_argument("--deployment-mode", default=None)
    ap.add_argument("--publicly-accessible", default=None, choices=["true", "false"])
    ap.add_argument("--region", required=True)
    ap.add_argument(
        "--client-cidr",
        action="append",
        default=[],
        help="a client CIDR the security group should allow (repeatable)",
    )
    args = ap.parse_args(argv)
    try:
        subnet_ids, sg_ids, mode = args.subnet_ids, args.security_groups, args.deployment_mode
        cli = [k for k, v in (("SubnetIds", subnet_ids), ("SecurityGroups", sg_ids)) if v]
        flag = None if args.publicly_accessible is None else args.publicly_accessible == "true"
        is_public = bool(flag)
        if args.create_broker_json:
            cbj = load_create_broker(args.create_broker_json)
            subnet_ids = subnet_ids or cbj.get("SubnetIds")
            sg_ids = sg_ids or cbj.get("SecurityGroups")
            mode = mode or cbj.get("DeploymentMode")
            if "PubliclyAccessible" in cbj:  # absent means private, as for CreateBroker
                value = cbj["PubliclyAccessible"]
                if not isinstance(value, bool):  # "true" passes here but not the CLI's check
                    raise CannotEvaluate(
                        "PubliclyAccessible in create-broker.json must be true or false (a JSON "
                        f"boolean), not {_clean(json.dumps(value), 40)}"
                    )
                if flag is not None and flag != value:
                    raise CannotEvaluate(
                        f"--publicly-accessible {args.publicly_accessible} disagrees with "
                        f"PubliclyAccessible {json.dumps(value)} in create-broker.json; make "
                        "them agree, or leave out the option"
                    )
                is_public = value
        validate_inputs(subnet_ids, sg_ids, mode, args.region, need_ids=not is_public, cli=cli)
        try:
            client_nets = [ipaddress.ip_network(c, strict=False) for c in args.client_cidr]
        except ValueError as e:
            raise CannotEvaluate(f"--client-cidr is not a valid CIDR: {_clean(str(e), 80)}") from e
        results = run(subnet_ids, sg_ids, mode, is_public, args.region, client_nets, cli=cli)
    except CannotEvaluate as e:
        print(f"FATAL: {e}", file=sys.stderr)
        return 3
    except (KeyError, IndexError, TypeError, ValueError) as e:  # unexpected AWS output shape
        print(
            f"FATAL: could not evaluate: unexpected {type(e).__name__} {_clean(str(e), 120)}",
            file=sys.stderr,
        )
        return 3
    statuses = {r["status"] for r in results}
    overall = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")
    print(json.dumps({"overall": overall, "region": args.region, "results": results}, indent=2))
    return {"PASS": 0, "WARN": 1, "FAIL": 2}[overall]


if __name__ == "__main__":
    sys.exit(main())
