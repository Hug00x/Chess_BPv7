# Decisão sobre o BPA

## Versão e construção

- Projeto: [dtn7-rs](https://github.com/dtn7/dtn7-rs).
- Revisão fixa: `dc26e2adcb506227d3c205bb25aa1a003d6688fd`.
- Versão declarada pelo código: `0.22.0`; não é a release binária `v0.21.0`.
- Imagem local: `dtn-chess-bpa:dc26e2ad-crc1`.
- Compilador e base Debian fixados por digest em `infra/Dockerfile`.
- Dependências Rust fixadas em `infra/dtn7.Cargo.lock`; construção com `--locked`.
- Funcionalidade de armazenamento: `store_sled`, sem funcionalidades por omissão.
- Licença do BPA: MIT ou Apache-2.0; ambas incluídas na imagem em
  `/usr/local/share/dtn7/`. Versões Debian em `/usr/local/share/package-versions.txt`;
  licenças dos pacotes em `/usr/share/doc/<pacote>/copyright`.

Os pacotes de ferramentas Debian são resolvidos durante a construção e as versões
efetivas ficam registadas. Para repetir a demonstração offline com o mesmo ambiente,
exportar/importar a imagem; não a reconstruir com pacotes potencialmente novos.

## Ajustes locais documentados

1. Retirou-se `examples` do workspace de compilação. O manifesto dos exemplos
   exige `dtn7 ^0.21.0`, incompatível com a biblioteca local `0.22.0`.
   Não se altera código do protocolo com esta alteração de compilação.
2. O primeiro ensaio real via WebSocket falhou: a API respondeu `200 Sent bundle`,
   mas o BPA registou `CRC check failed` nos blocos primário e canónico.
   Ver `evidence/1-transporte/network-initial/earth.log` e `summary.json`.
3. `set_crc(CRC_32)` define o tipo; a validação de envio ocorre antes da serialização
   que calcularia o valor. A correção `infra/patches/finalize-crc.patch` chama
   `bndl.calculate_crc()` da biblioteca **bp7 0.12.0** nos pontos de criação
   WebSocket e HTTP. Não se implementou um novo BPA ou um cálculo próprio de CRC.

A imagem distingue a alteração com o sufixo `crc1` e uma label. Esta revisão com
correção local deve ser identificada no relatório, sem a descrever como upstream
sem alterações. As evidências da versão sem correção são mantidas como diagnóstico.

## Configuração da rede

- CLA configurada: `tcp`, porta 4556. A identificação TCPCLv4 deve também ser
  confirmada na captura; não basta o nome da opção.
- Rotas estáticas em `infra/config/*.routes`; cada regra tem quatro campos
  separados por espaços: prioridade, origem, destino e próximo nó.
  A origem usa `**`: o matcher trata `/` como separador, pelo que `*` não
  cobre um EID `dtn://.../servico`. Esta diferença foi apanhada no ensaio
  `network-crc1` e corrigida antes de repetir os testes.
- Descoberta: `--disable_nd` e intervalo `0s`.
- Armazenamento: `sled`, `/data/store.db`, um volume independente por nó.
- Janitor: 1 s para limpeza e novas tentativas de encaminhamento.
- IDs de nó com barra final: `dtn://earth/`, `dtn://relay/`, `dtn://moon/`.
- Serviços: `dtn://earth/chess`, `dtn://moon/chess`; `lab` reservado aos ensaios.
- Duas redes internas; nenhum namespace de rede partilhado entre jogadores.

Ter volume persistente não prova recuperação após reinício. T7 permanece opcional
até ser ensaiado. O relay tem só o BPA e armazenamento, sem regras de xadrez.

## API consultada na revisão fixa

Fonte: [documentação da API](https://github.com/dtn7/dtn7-rs/blob/dc26e2adcb506227d3c205bb25aa1a003d6688fd/doc/http-client-api.md)
e implementação em `core/dtn7/src/dtnd/{httpd,ws}.rs`.

| Operação | Interface |
| --- | --- |
| Identidade e endpoints locais | `GET /status/nodeid`, `GET /status/eids` |
| Peers e armazenamento | `GET /status/peers`, `GET /status/bundles`, `GET /status/store` |
| Registar serviço | `GET /register?chess` (já configurado, evitar voltar a registar) |
| Enviar com EID de serviço explícito | WebSocket `/ws`, comando texto `/json`, frame binário contendo JSON |
| Subscrever | Mesmo WebSocket, comando texto `/subscribe dtn://earth/chess` |
| Receber por polling | `GET /endpoint?lab` (retira o próximo bundle da fila local) |
| Descarregar bundle por ID | `GET /download?<bundle-id>` |
| Enviar payload por HTTP | `POST /send?dst=<eid>&lifetime=<duracao>`; origem é o ID do nó |

Uma resposta positiva à submissão não comprova encaminhamento nem entrega.
A aplicação tem de aguardar o ACK remoto, ele próprio num bundle.

`/download` e `/endpoint` fazem `to_cbor()` sobre o objeto recuperado: os bytes
são uma **resserialização da API**, não a captura original no fio. Usar o PCAP
como evidência de tráfego. O modo JSON do WebSocket transporta `data` em base64,
com `lifetime` em milissegundos; a sonda usa esta interface sem construir BPv7.

Não foi assumido um fluxo completo de telemetria de todos os estados de bundles.
Os logs do BPA e consultas de armazenamento são as fontes de observação desta base.

