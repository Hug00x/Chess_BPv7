# DTN Chess - laboratório BPv7

Preparação da componente de redes do projeto. A aplicação de xadrez fica a cargo
do colega; esta base fornece três BPAs, contactos controlados e testes de transporte.
Os documentos de origem são uma proposta e um prompt de implementação, não um
registo de funcionalidades já concluídas.

## Executar no Ubuntu/WSL

Abrir o terminal Ubuntu na pasta deste repositório. É necessário Docker Engine
com Compose a funcionar no Ubuntu. Neste computador, o Docker foi encontrado
no WSL, sem depender de um executável `docker` no PowerShell.

```bash
docker compose -f infra/compose.local.yml build earth
docker compose -f infra/compose.local.yml up -d --no-build --wait
docker compose -f infra/compose.local.yml ps
```

A primeira construção requer Internet e compila Rust. As execuções posteriores
usam a imagem local. O nome do projeto Docker é `dtn-chess-lab`.

```bash
python3 experiments/run_network.py --run-id ensaio-01 --holds 10 60 --expiry
```

Usar um identificador novo em cada execução. O executor guarda comandos, versões,
eventos CSV, logs, bundles CBOR e `relay.pcap` em `evidence/fase1/<run-id>/`.
Restaura os contactos no fim, incluindo em caso de falha.

Para verificar as APIs usadas pelo backend, com um endpoint de ensaio separado:

```bash
python3 experiments/check_api.py --run-id api-01
```

Para descodificar uma captura e verificar os CRCs com o Wireshark/TShark, executar
no PowerShell a partir da pasta do projeto (a opção de execução só afeta este processo):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File experiments/dissect.ps1 -Pcap evidence/fase1/network-r3/relay.pcap
```

## Controlar contactos

```bash
bash infra/contact.sh close sat-moon
bash infra/contact.sh open earth-sat
bash infra/contact.sh close earth-sat
bash infra/contact.sh open sat-moon
bash infra/contact.sh restore
```

O script atua apenas no TCP/4556 dos pares dentro dos contentores. As duas redes
Docker são internas e o encaminhamento IP está desativado no relay. Os endereços
`172.30.71.0/24` e `172.30.72.0/24` são alocações deste laboratório virtual;
não representam IPs dos portáteis ou da universidade. Se existir sobreposição
com outra rede Docker, escolher outras sub-redes e atualizar Compose, peers e script.

## Integração com o xadrez

Os serviços `earth` e `moon` têm os endpoints `chess` e `lab`. Os ensaios usam
apenas `lab`. O relay não tem aplicação nem endpoint de xadrez.

O backend do jogador deve partilhar o namespace de rede do BPA local, para
aceder a `http://127.0.0.1:3000` e `ws://127.0.0.1:3000/ws`. Não há portas
HTTP publicadas nem `--unsafe-httpd`. Ver [contrato de integração](docs/integracao-colega.md)
para o formato exato, a subscrição e o exemplo de Compose.

## Evidências e limites

Consultar [estado da validação](docs/estado-validacao.md),
[decisão sobre o BPA](docs/decisao-bpa.md) e [plano T1-T4](docs/plano-experiencias.md).
Os ensaios desta base transportam payloads de laboratório: não validam jogadas,
ACKs de aplicação, deduplicação SQLite ou igualdade de FEN.

A montagem em dois portáteis ainda precisa de configuração e execução próprias.
Ver [passagem para dois portáteis](docs/dois-portateis.md). O Compose local
não comunica automaticamente entre máquinas.

## Parar e preparar o modo offline

```bash
docker compose -f infra/compose.local.yml stop
# Preserva os volumes e as evidências.

mkdir -p output/offline
docker image save -o output/offline/dtn-chess-bpa-dc26e2ad-crc1.tar dtn-chess-bpa:dc26e2ad-crc1
# No outro computador, depois de copiar o ficheiro:
docker image load -i output/offline/dtn-chess-bpa-dc26e2ad-crc1.tar
```

Na demonstração usar `up --no-build`, sem descarregar imagens. Guardar também
as imagens e dependências da aplicação quando estiver pronta. Não usar
`down -v` para parar uma partida: apagaria o armazenamento dos BPAs.

## Organização do trabalho

| Responsável proposto | Trabalho |
| --- | --- |
| Hugo | Infraestrutura BPv7, contactos, capturas, experiências de rede e análise para o póster |
| Colega | Backend/frontend de xadrez, estado local, ACK, deduplicação, reenvio e persistência da partida |
| Ambos | Acordar a interface; validar FEN; integrar e testar em dois portáteis; ensaiar a demonstração |

Os ficheiros fornecidos indicam entrega em **14/12/2026** e apresentação em
**16/12/2026**. Em 12/12, a prioridade é integrar e validar o percurso real,
depois recolher evidências e preparar o póster. O inspetor visual e os testes
opcionais só entram depois de o caminho obrigatório estar demonstrado.

