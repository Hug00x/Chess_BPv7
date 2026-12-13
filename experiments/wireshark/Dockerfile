# Wireshark/TShark 4.6 num ecrã virtual (Xvfb), só para capturas de ecrã e dissecação.
# docker build -t dtn-chess-wireshark:local experiments/wireshark
FROM ubuntu:26.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends wireshark tshark xvfb xdotool imagemagick fonts-lato fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
