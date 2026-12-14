# Evidências

Saídas brutas de execuções reais, uma pasta por execução. Os ficheiros não são
editados depois de recolhidos; os caminhos dentro deles podem referir os nomes
antigos das pastas (`fase1`, `api`, `app`, `preparation`).

| Pasta | Fase | Resumo |
| --- | --- | --- |
| `0-build/` | Compilação do dtn7-rs | Logs de build, incluindo as falhas iniciais |
| `1-transporte/` | Transporte com sondas (sem xadrez) | `network-*`, `expiry-r4` |
| `2-api-bpa/` | API WebSocket/HTTP do BPA | `api-r1` |
| `3-aplicacao/` | Campanha T1–T4 da aplicação, um computador | `app-r1`, `smoke-1`, `smoke-2` |
| `4-dois-pcs/` | Partida em dois computadores na LAN | Log e estado final da Terra |

Interpretação: [docs/estado-validacao.md](../docs/estado-validacao.md).
