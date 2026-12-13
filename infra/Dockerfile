FROM rust:slim-bookworm@sha256:e7e97f5b70b6b2ddad4aa07a235d2cf56863618ea254483aebf9e93fbac6f3bc AS build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gcc libc6-dev patch \
    && rm -rf /var/lib/apt/lists/*
ARG DTN7_COMMIT=dc26e2adcb506227d3c205bb25aa1a003d6688fd
RUN curl --fail --location --retry 3 "https://codeload.github.com/dtn7/dtn7-rs/tar.gz/${DTN7_COMMIT}" \
    | tar -xz -C /opt && mv "/opt/dtn7-rs-${DTN7_COMMIT}" /opt/dtn7
WORKDIR /opt/dtn7
# O workspace upstream ainda referencia 0.21 nos exemplos; compilamos só o BPA.
RUN sed -i '/    "examples"/d' Cargo.toml
COPY dtn7.Cargo.lock ./Cargo.lock
COPY patches /patches
RUN patch -p1 < /patches/finalize-crc.patch
# Por omissão 2 jobs (portáteis modestos); em máquinas maiores: --build-arg CARGO_BUILD_JOBS=8.
ARG CARGO_BUILD_JOBS=2
RUN cargo build --locked --release --jobs ${CARGO_BUILD_JOBS} --no-default-features --features store_sled -p dtn7 \
    --bin dtnd --bin dtnsend --bin dtnrecv --bin dtnquery

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
LABEL org.opencontainers.image.revision="dc26e2adcb506227d3c205bb25aa1a003d6688fd" \
      pt.ubi.dtn-chess.patch="finalize-generated-crc-v1"
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl iptables tcpdump python3 python3-cbor2 python3-websocket \
    && dpkg-query -W > /usr/local/share/package-versions.txt \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/dtn7/target/release/dtnd /opt/dtn7/target/release/dtnsend /opt/dtn7/target/release/dtnrecv /opt/dtn7/target/release/dtnquery /usr/local/bin/
COPY --from=build /opt/dtn7/Cargo.lock /usr/local/share/dtn7/Cargo.lock
COPY --from=build /opt/dtn7/LICENSE-MIT /opt/dtn7/LICENSE-APACHE /usr/local/share/dtn7/
WORKDIR /data
ENTRYPOINT ["dtnd"]

