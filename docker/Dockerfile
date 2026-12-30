# IceRoot testnet node (Heartwood Core): the published Linux binary and the
# join bundle with the network files.
#
# Both are checked against SHA256SUMS, and SHA256SUMS against the signature of
# the release key below (fingerprint from docs.iceroot.com).

# The binary needs glibc 2.39.
FROM ubuntu:24.04 AS release

ARG ICEROOT_RELEASE=0.2.3-testnet.1
ARG RELEASE_KEY=53D39696212AC109D478F9E1F97F54EADC7EA44B

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl gpg gpgv

WORKDIR /release
RUN set -eu; \
    tag="v${ICEROOT_RELEASE}"; \
    base="https://github.com/iceroot-network/heartwood-core/releases/download/${tag}"; \
    archive="heartwood-${tag}-x86_64-unknown-linux-gnu.tar.gz"; \
    for f in "${archive}" join-bundle.tar.gz SHA256SUMS SHA256SUMS.asc signing-key.asc; do \
        curl -fsSLO "${base}/${f}"; \
    done; \
    gpg --batch --dearmor < signing-key.asc > release-key.gpg; \
    gpgv --keyring /release/release-key.gpg --status-fd 1 SHA256SUMS.asc SHA256SUMS > status; \
    grep -F "VALIDSIG ${RELEASE_KEY} " status; \
    grep -F "  ${archive}" SHA256SUMS; \
    grep -F "  join-bundle.tar.gz" SHA256SUMS; \
    sha256sum -c SHA256SUMS; \
    tar xzf "${archive}" heartwood; \
    mkdir crypto; \
    tar xzf join-bundle.tar.gz -C crypto --no-same-owner; \
    chmod 0755 heartwood; \
    chmod 0644 crypto/*

FROM ubuntu:24.04

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl jq && \
    rm -rf /var/lib/apt/lists/*

COPY --from=release /release/heartwood /usr/local/bin/heartwood
COPY --from=release /release/crypto /opt/iceroot/crypto
COPY --chmod=0644 peers.json /opt/iceroot/peers.json
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh

RUN heartwood version --verbose

RUN useradd --system --uid 10001 --home-dir /var/lib/iceroot --shell /usr/sbin/nologin iceroot && \
    mkdir -p /var/lib/iceroot && chown iceroot:iceroot /var/lib/iceroot

USER 10001
ENV HOME=/var/lib/iceroot
WORKDIR /var/lib/iceroot

# P2P, API (loopback only)
EXPOSE 17668/tcp 17669/tcp

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
