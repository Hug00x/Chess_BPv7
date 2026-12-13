#!/bin/sh
# Uso: shot.sh <frame> < captura.pcap > ecrã.png
# Abre a captura no Wireshark num ecrã virtual, seleciona o frame, expande os
# protocolos TCPCLv4 e BPv7 nos detalhes e devolve o ecrã em PNG.
cat > /tmp/relay.pcap
Xvfb :99 -screen 0 1680x1050x24 >/dev/null 2>&1 &
sleep 1
export DISPLAY=:99
wireshark -r /tmp/relay.pcap -Y bpv7 -g "$1" >/dev/null 2>&1 &
sleep 12
window=$(xdotool search --onlyvisible --class wireshark | tail -1)
xdotool windowmove "$window" 0 0 windowsize "$window" 1680 1050
sleep 2
# Posições fixas da janela de 1680x1050: linhas TCPCLv4 e BPv7 nos detalhes.
xdotool mousemove 300 636 click 1 key shift+Right
sleep 1
xdotool mousemove 300 622 click 1 key shift+Right
sleep 2
import -window root png:-
