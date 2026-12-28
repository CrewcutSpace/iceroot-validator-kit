#!/usr/bin/env python3
"""Prometheus exporter for an IceRoot validator (Heartwood Core).

The node has no /metrics. This exporter reads its HTTP API and the public one
and exports the node (sync, height, finality, block age, release) and, for one
validator: status, seat, rank, votes, attestations, blocks, jail and evidence.

Standard library only, read only, no keys. Configuration through environment
variables:

  ICEROOT_VALIDATOR   validator name or address (ice1... / tice1...)  required
  ICEROOT_NETWORK     network name          default testnet
  ICEROOT_LOCAL_API   your relay's API      default http://127.0.0.1:17669/api
  ICEROOT_PUBLIC_API  reference API         default https://api-testnet.iceroot.com/api
  LISTEN_ADDR         host:port to serve    default 0.0.0.0:7981

The validator is read from the public API, so its status is what the network
sees and stays visible while your own relay is down.
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VALIDATOR = os.environ.get("ICEROOT_VALIDATOR", "").strip().lower()
NETWORK = os.environ.get("ICEROOT_NETWORK", "testnet")
LOCAL_API = os.environ.get("ICEROOT_LOCAL_API", "http://127.0.0.1:17669/api").rstrip("/")
PUBLIC_API = os.environ.get("ICEROOT_PUBLIC_API", "https://api-testnet.iceroot.com/api").rstrip("/")
LISTEN_ADDR = os.environ.get("LISTEN_ADDR", "0.0.0.0:7981")

RELEASES = "https://api.github.com/repos/iceroot-network/heartwood-core/releases/latest"
RELEASE_TTL = 900
UNIT = 10**18
USER_AGENT = "iceroot-validator-monitoring/1.0"

_release = {"tag": None, "at": 0.0}
_release_lock = threading.Lock()


def fetch(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def call(base, route, body=None):
    """One API answer, or None: a failed call only drops its own metrics."""
    request = {"network_identifier": {"blockchain": "iceroot", "network": NETWORK}, **(body or {})}
    try:
        return fetch(f"{base}/{route}", request)
    except urllib.error.HTTPError as e:
        try:
            answer = json.load(e)
        except ValueError:
            answer = {}
        if answer.get("message") == "validator_not_found":
            return {"not_found": True}
        print(f"{base}/{route} failed: {e} {answer.get('message', '')}", file=sys.stderr, flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"{base}/{route} failed: {e}", file=sys.stderr, flush=True)
    return None


def latest_release():
    """Tag of the newest Heartwood Core release, asked at most every 15 minutes."""
    with _release_lock:
        if time.time() - _release["at"] > RELEASE_TTL:
            _release["at"] = time.time()
            try:
                _release["tag"] = fetch(RELEASES)["tag_name"]
            except Exception as e:  # noqa: BLE001 - keep the last known tag
                print(f"release check failed: {e}", file=sys.stderr, flush=True)
        return _release["tag"]


class Out:
    """Collects gauges in the Prometheus text format, one HELP/TYPE per name."""

    def __init__(self):
        self.series = {}
        self.help = {}

    def g(self, name, value, help_, labels=None):
        self.help.setdefault(name, help_)
        lbl = ""
        if labels:
            esc = {k: str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") for k, v in labels.items()}
            lbl = "{" + ",".join(f'{k}="{v}"' for k, v in esc.items()) + "}"
        self.series.setdefault(name, []).append(f"{name}{lbl} {value}")

    def text(self):
        out = []
        for name, lines in self.series.items():
            out.append(f"# HELP {name} {self.help[name]}\n# TYPE {name} gauge")
            out.extend(lines)
        return "\n".join(out) + "\n"


def chain(out, prefix, who, status):
    out.g(f"{prefix}_up", int(status is not None), f"{who} answered /network/status")
    if status is None:
        return
    meta = status["metadata"]
    age = time.time() - status["current_block_timestamp"] / 1000
    out.g(f"{prefix}_height", status["current_block_identifier"]["index"], f"Height, {who}")
    out.g(f"{prefix}_round", meta["round"], f"Round of the tip, {who}")
    out.g(f"{prefix}_last_block_age_seconds", round(max(age, 0), 1), f"Seconds since the last block, {who}")
    if "finalized_height" in meta:
        out.g(f"{prefix}_finalized_height", meta["finalized_height"], f"Finalized height, {who}")


def collect():
    if VALIDATOR.startswith(("ice1", "tice1")):
        me = {"validator_identifier": {"address": VALIDATOR}}
    else:
        me = {"validator_identifier": {"name": VALIDATOR}}
    calls = {
        "node": (LOCAL_API, "network/status"),
        "net": (PUBLIC_API, "network/status"),
        "stall": (PUBLIC_API, "finality/stall"),
        "validator": (PUBLIC_API, "validator", me),
        "seat": (PUBLIC_API, "finality/validator", me),
        "evidence": (PUBLIC_API, "finality/evidence", {**me, "limit": 1}),
        "round": (PUBLIC_API, "round/validators"),
        "active": (PUBLIC_API, "validator/list", {"status": ["active"], "limit": 100}),
    }
    with ThreadPoolExecutor(4) as pool:
        futures = {k: pool.submit(call, *v) for k, v in calls.items()}
        release = pool.submit(latest_release)
        r = {k: f.result() for k, f in futures.items()}
        latest = release.result()

    out = Out()
    node, net = r["node"], r["net"]

    chain(out, "iceroot_node", "your relay", node)
    if node is not None:
        meta = node["metadata"]
        mine = meta.get("release") or meta["software_version"]
        out.g("iceroot_node_synced", int(node["sync_status"]["synced"]), "The relay reports itself synced")
        out.g("iceroot_node_info", 1, "Release the relay runs", {"release": mine})
        coming = meta.get("unknown_activation") or {}
        out.g("iceroot_node_upgrade_required", int(bool(coming.get("upgrade_required"))),
              "The relay holds before an activation its release does not know")
        out.g("iceroot_node_unknown_activation_height", coming.get("height", 0),
              "Height of an announced activation the relay does not know (0 = none)")
        if latest and meta.get("release"):
            out.g("iceroot_node_outdated", int(mine != latest), "The relay does not run the newest release")
    if latest:
        out.g("iceroot_release_latest_info", 1, "Newest Heartwood Core release", {"release": latest})

    chain(out, "iceroot_network", "the public API", net)
    seats = 0
    if net is not None:
        seats = net["metadata"]["seats"]
        out.g("iceroot_network_seats", seats, "Seats of the network")
    if r["stall"] and r["stall"].get("enforced"):
        out.g("iceroot_network_finality_ok", int(r["stall"]["level"] == "ok"), "Finality advances on the network")

    active = r["active"]
    if active is not None:
        out.g("iceroot_network_active_validators", active["total_count"], "Active validators, seated or waiting")
        last = next((v for v in active["validators"] if v["ranking"].get("rank") == seats), None)
        if last:
            out.g("iceroot_network_seat_cutoff_root", int(last["ranking"]["vote_weight"]) / UNIT,
                  "Vote weight of the last rank within the seats, ROOT")

    answer = r["validator"]
    if answer is None:
        return out
    out.g("iceroot_validator_registered", int("validator" in answer), "The validator is registered")
    if "validator" not in answer:
        return out
    v = answer["validator"]
    rank, attested = v["ranking"], v.get("attestation") or {}
    out.g("iceroot_validator_info", 1, "Name, address, status and the release its forger announces", {
        "name": v["name"], "address": v["address"], "status": v["status"],
        "release": attested.get("release") or attested.get("software_version", "")})
    out.g("iceroot_validator_active", int(v["status"] == "active"), "The status is active, not resigned")
    out.g("iceroot_validator_vote_weight_root", int(rank["vote_weight"]) / UNIT,
          "Vote weight at the latest round snapshot, ROOT")
    out.g("iceroot_validator_voters", rank["voters"], "Accounts that vote for the validator")
    if "rank" in rank:
        out.g("iceroot_validator_rank", rank["rank"], "Rank by votes among the active validators")
    out.g("iceroot_validator_attestation_round", attested.get("round", 0),
          "Round of the forger's newest online attestation (0 = none seen)")
    if "vote_offline" in v:
        out.g("iceroot_validator_vote_offline", int(v["vote_offline"]),
              "New votes for the validator are refused because it looks offline")

    seat = r["seat"]
    if seat and seat.get("enforced"):
        out.g("iceroot_validator_seated", int(seat["seated"]), "The validator holds a seat this round")
        out.g("iceroot_validator_jailed", int(seat["jailed"] is not None), "The validator is jailed")
        out.g("iceroot_validator_jailed_until_round", (seat["jailed"] or {}).get("until_round", 0),
              "Round in which the jail ends (0 = not jailed)")
        if seat["seated"] and r["round"]:
            entry = next((x for x in r["round"]["validators"] if x["address"] == v["address"]), None)
            if entry:
                out.g("iceroot_validator_round_blocks", entry["blocks_produced"],
                      "Blocks produced in the current round (one slot a round)")
    if r["evidence"] and "total_count" in r["evidence"]:
        out.g("iceroot_validator_evidence", r["evidence"]["total_count"],
              "Recorded evidence of contradicting signatures")

    balance = call(PUBLIC_API, "account/balance", {"account_identifier": {"address": v["address"]}})
    if balance and balance.get("balances"):
        out.g("iceroot_validator_balance_root", int(balance["balances"][0]["value"]) / UNIT,
              "Balance of the validator account, ROOT")
    return out


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/metrics":
            self._send(200, collect().text().encode(), "text/plain; version=0.0.4")
        elif self.path == "/":
            self._send(200, b"iceroot-validator-monitoring: /metrics\n")
        else:
            self._send(404, b"not found\n")

    def _send(self, code, data, ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):  # quiet: failed calls are logged in call()
        pass


def main():
    if not re.fullmatch(r"[a-z0-9]+", VALIDATOR):
        sys.exit("set ICEROOT_VALIDATOR to the validator's name or address")
    host, port = LISTEN_ADDR.rsplit(":", 1)
    print(f"iceroot exporter for {VALIDATOR} on {LISTEN_ADDR} (local {LOCAL_API}, public {PUBLIC_API})", flush=True)
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
