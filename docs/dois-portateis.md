# Montagem em dois portáteis

| Portátil | Corre | Publica na LAN |
| --- | --- | --- |
| A («Terra») | BPA Terra, BPA satélite (relay), aplicação da Terra, telemetria | TCPCLv4 do relay (`TERRA_LAN_IP:TERRA_DTN_PORT`) |
| B («Lua») | BPA Lua, aplicação da Lua | TCPCLv4 da Lua (`LUA_LAN_IP:LUA_DTN_PORT`) |

Continuam a existir três nós BPv7 e dois contactos. O contacto Terra–satélite fica
dentro do portátil A (rede Docker interna); o contacto satélite–Lua atravessa a LAN.
A Terra só está na rede interna, por isso não tem caminho direto para a Lua.
As interfaces das aplicações só ficam em `127.0.0.1` de cada portátil.

## Preparação (com Internet, antes do dia)

Em cada portátil, com o repositório na mesma versão:

```bash
docker compose -f infra/compose.local.yml build earth
docker compose -f infra/compose.local.yml -f infra/compose.app.yml build earth-app
# ou copiar as imagens: docker image save/load (ver README)
```

## No dia

1. Ligar os dois portáteis à mesma rede e anotar os IPs (`ip -4 addr`).
   Confirmar que a rede permite TCP entre eles (redes de convidados costumam isolar
   clientes; um hotspot do telemóvel funciona).
2. Nos dois portáteis:

   ```bash
   cp infra/lan/.env.example infra/lan/.env      # preencher TERRA_LAN_IP e LUA_LAN_IP
   bash infra/lan/configure.sh                   # gera infra/lan/generated/*.toml
   ```

3. Portátil B (Lua):

   ```bash
   docker compose --env-file infra/lan/.env -f infra/lan/compose.lua.yml up -d --wait
   ```

4. Portátil A (Terra):

   ```bash
   docker compose --env-file infra/lan/.env -f infra/lan/compose.terra.yml up -d --wait
   uv run --project backend python -m dtn_chess.telemetry \
     --compose-file infra/lan/compose.terra.yml --contact-script infra/lan/contact.sh
   ```

5. Verificar: no relay, `docker compose --env-file infra/lan/.env -f infra/lan/compose.terra.yml logs relay | grep "Started TCP session"`
   deve mostrar sessões com `dtn://earth/` e `dtn://moon/`. Jogar uma jogada em
   <http://127.0.0.1:8001> e confirmar no portátil B (<http://127.0.0.1:8002>).

## Contactos na LAN

```bash
bash infra/lan/contact.sh close sat-moon
bash infra/lan/contact.sh status
bash infra/lan/contact.sh restore
```

Corre só no portátil A e só altera o contentor do relay: os dois contactos passam
por ele. As regras usam a sub-rede interna Terra–relay em vez do IP do portátil B,
porque o NAT do Docker (ou do WSL) pode trocar o endereço de origem. Como no
laboratório local, os RST passam, para que usar um contacto fechado termine a
sessão TCPCL dos dois lados em vez de a deixar congelada. O Observatório da
telemetria usa este script com `--contact-script`.

## WSL2 e firewall

- Em WSL2 com rede NAT, publicar uma porta no Docker do WSL não a torna acessível
  pelo IP do Windows. Usar o modo de rede «mirrored» do WSL (`networkingMode=mirrored`
  em `.wslconfig`) ou um encaminhamento explícito
  (`netsh interface portproxy add v4tov4 listenport=4556 connectaddress=<IP do WSL> connectport=4556`)
  e permitir a porta na firewall do Windows. Registar a opção usada e removê-la no fim.
- Não alterar firewalls da universidade. Só a porta TCPCL é necessária entre os portáteis.

## Evidência

Guardar os logs dos BPAs, `relay.pcap` e as FEN finais numa pasta `evidence/lan-2hosts/`,
separada dos ensaios locais, e declarar no póster qual das condições foi usada.

## Estado

Ainda não ensaiado. Os ficheiros de `infra/lan/` foram escritos para este
procedimento, mas não correram nem num só computador nem em dois portáteis.
Antes da demonstração, ensaiar primeiro num computador (os dois projetos
Compose com o IP da LAN desse computador) e depois nos dois portáteis.
