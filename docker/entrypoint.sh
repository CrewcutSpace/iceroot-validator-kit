#!/bin/sh
# entrypoint.sh setup              writes the configuration and the keys, then exits
# entrypoint.sh relay|forger ...   runs one role
# entrypoint.sh synced             succeeds while the relay is synced (health check)
#
# /keys/passphrase     passphrase of the key files
# /keys/node.key       node key of the validator; without it setup creates one
# /keys/consensus.key  consensus key, needed when ICEROOT_VALIDATOR is set
set -eu
umask 077

CONFIG="$HOME/.config/heartwood/testnet"
KEYS=/keys
PASS=/run/iceroot/passphrase

# The node accepts only a private regular file of its own user, which a mounted
# secret is not. The copy lives in memory.
copy_passphrase() {
    cat "$KEYS/passphrase" > "$PASS.$$"
    mv "$PASS.$$" "$PASS"
}

setup() {
    # Kubernetes adds group access to a volume (fsGroup), and the node refuses
    # key files that others can read.
    for d in "$HOME/.config" "$HOME/.local" "$HOME/.cache"; do
        [ ! -d "$d" ] || chmod -R go= "$d"
    done

    [ -f "$CONFIG/app.json" ] || heartwood config publish --network testnet

    # The network files belong to the release: always those of this image.
    mkdir -p "$CONFIG/crypto"
    cp /opt/iceroot/crypto/*.json "$CONFIG/crypto/"

    [ "$(jq '.list | length' "$CONFIG/peers.json")" -gt 0 ] || cp /opt/iceroot/peers.json "$CONFIG/peers.json"

    cd "$CONFIG"
    if [ -f "$KEYS/node.key" ]; then
        cat "$KEYS/node.key" > node.key
    elif [ ! -f node.key ]; then
        heartwood key new node.key --passphrase-file "$PASS"
    fi
    heartwood config node-key --network testnet --keystore node.key --force
    id=$(heartwood config node-key --network testnet --show-node-id --passphrase-file "$PASS")
    echo "node id: $id"

    [ -n "${ICEROOT_VALIDATOR:-}" ] || return 0

    cat "$KEYS/consensus.key" > consensus.key
    heartwood config forger --network testnet --address "$ICEROOT_VALIDATOR" \
        --consensus-keystore consensus.key --force

    # The forger signs only for a relay it can name.
    jq --arg id "$id" '(.forger.plugins[] | select(.package == "heartwood-forger")).options.relays =
        [{address: "127.0.0.1", port: 17668, nodeId: $id}]' app.json > app.json.new
    mv app.json.new app.json
}

synced() {
    curl -fsS -m5 -H 'content-type: application/json' \
        -d '{"network_identifier":{"blockchain":"iceroot","network":"testnet"}}' \
        http://127.0.0.1:17669/api/network/status | jq -e '.sync_status.synced' > /dev/null
}

role=${1:-}
[ $# -eq 0 ] || shift
case "$role" in
    setup) copy_passphrase; setup ;;
    relay|forger)
        copy_passphrase
        exec heartwood "$role" run --network testnet --passphrase-file "$PASS" "$@" ;;
    synced) synced ;;
    *) echo "usage: setup | relay | forger | synced" >&2; exit 2 ;;
esac
