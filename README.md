# IceRoot Validator Monitoring

Prometheus exporter, alert rules and a Grafana dashboard for [IceRoot](https://iceroot.com/) validators
running [Heartwood Core](https://github.com/iceroot-network/heartwood-core).

The node has no `/metrics`. This kit reads its HTTP API and the public one and answers the questions a validator
operator has: do I have a seat, how many votes are missing for one, does the network see my forger, do I produce
my blocks, is the relay synced and on the current release. It alerts you the moment one of the answers changes.

| | |
|---|---|
| **Exporter** | Reads the relay's API and the public API. Read only, no keys, Python standard library only. Runs as a Docker container or a systemd service. |
| **Alerts** | Relay down, not synced or behind, network stalled, forger not seen by the network, no block for three rounds, seat lost, jailed, new evidence, not active, upgrade announced, new release. |
| **Dashboard** | Status, seat, rank, forger, votes and votes missing for a seat, block of the round, evidence, node health and trends. |

## Requirements

- A Heartwood Core relay with its API on (default `127.0.0.1:17669` on testnet).
- Prometheus (and Alertmanager for notifications), Grafana 10+.
- The name or address of your validator.

## 1. Run the exporter

### Docker

```bash
docker run -d --name iceroot-exporter --restart unless-stopped --network host \
  -e ICEROOT_VALIDATOR=<your validator name> \
  ghcr.io/crewcutspace/iceroot-validator-exporter:main
```

`--network host` lets the container reach the relay's API on `127.0.0.1`, so the API can stay on loopback. Build
the image yourself with `docker build -t iceroot-validator-exporter exporter/` if you prefer.

### systemd

```bash
sudo install -m 0755 exporter/iceroot_exporter.py /usr/local/bin/iceroot_exporter.py
sudo install -m 0644 systemd/iceroot-exporter.service /etc/systemd/system/
sudo systemctl edit iceroot-exporter    # [Service] Environment=ICEROOT_VALIDATOR=<your validator name>
sudo systemctl daemon-reload && sudo systemctl enable --now iceroot-exporter
```

### Check

```bash
curl -s localhost:7981/metrics | grep -E 'validator_(seated|rank|vote_weight)|node_synced'
```

| Variable | Default | |
|---|---|---|
| `ICEROOT_VALIDATOR` | — | validator name or address, required |
| `ICEROOT_NETWORK` | `testnet` | network name |
| `ICEROOT_LOCAL_API` | `http://127.0.0.1:17669/api` | your relay |
| `ICEROOT_PUBLIC_API` | `https://api-testnet.iceroot.com/api` | reference for the network and the validator |
| `LISTEN_ADDR` | `0.0.0.0:7981` | open `7981` to your Prometheus only |

## 2. Prometheus

Add the job from [`prometheus/scrape.yml`](prometheus/scrape.yml) and load the rules:

```yaml
rule_files:
  - /etc/prometheus/rules/iceroot-alerts.yml   # prometheus/alerts.yml from this repo
```

One scrape makes about ten small API requests; keep the interval at 60 s.

## 3. Grafana

**Dashboards → New → Import → Upload JSON file** → [`grafana/iceroot-validator.json`](grafana/iceroot-validator.json),
then pick your Prometheus datasource.

## Metrics

`iceroot_node_*` come from your relay, everything else from the public API, so the validator's status is what the
network sees and stays visible while your relay is down.

| Metric | Meaning |
|---|---|
| `iceroot_node_up`, `iceroot_node_synced` | the relay answers and reports itself synced |
| `iceroot_node_height`, `_finalized_height`, `_round`, `_last_block_age_seconds` | chain position of the relay |
| `iceroot_node_info{release}`, `iceroot_release_latest_info{release}` | release the relay runs and the newest one on GitHub |
| `iceroot_node_outdated` | 1 when the relay does not run the newest release |
| `iceroot_node_unknown_activation_height` | height of an announced activation the release does not know (0 = none) |
| `iceroot_node_upgrade_required` | 1 when the relay holds before that activation |
| `iceroot_network_up`, `_height`, `_finalized_height`, `_round`, `_last_block_age_seconds` | the network |
| `iceroot_network_finality_ok` | 1 while finality advances |
| `iceroot_network_seats`, `iceroot_network_active_validators` | seats and active validators |
| `iceroot_network_seat_cutoff_root` | vote weight of the last rank within the seats, ROOT |
| `iceroot_validator_registered`, `iceroot_validator_active` | registered; active and not resigned |
| `iceroot_validator_info{name,address,status,release}` | status and the release the forger announces |
| `iceroot_validator_seated` | 1 while the validator holds a seat |
| `iceroot_validator_rank`, `_vote_weight_root`, `_voters` | rank and votes at the latest round snapshot |
| `iceroot_validator_round_blocks` | blocks produced in the current round; absent without a seat |
| `iceroot_validator_attestation_round` | round of the forger's newest online attestation (0 = none seen) |
| `iceroot_validator_vote_offline` | 1 when new votes are refused because the validator looks offline |
| `iceroot_validator_jailed`, `_jailed_until_round`, `iceroot_validator_evidence` | jail and recorded evidence |
| `iceroot_validator_balance_root` | balance of the validator account, ROOT |

## How the alerts read

- **Forger not seen:** a waiting validator attests too, so this works before you have a seat. It covers a stopped
  forger, a forger without a link to its relay and a wrong consensus key.
- **No block for three rounds:** a seated validator has one slot a round (53 slots of 8 seconds, about 7 minutes).
  One empty slot can happen; 24 silent rounds resign the validator automatically.
- **Evidence and jail:** two forgers ran with one consensus key. Stop all but one first, then investigate.
- **Upgrade announced:** seated validators announce a protocol change your release does not know. The relay stops
  at that height until you upgrade.
- **Votes to a seat** on the dashboard is the weight of the last rank within the seats minus yours.

## License

MIT — by [CrewcutSpace](https://crewcut.space). Issues and pull requests welcome.
