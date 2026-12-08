# ADR-004: API versionada

Status: aceito

Data: 2026-12-08

## Contexto

Contratos HTTP precisam evoluir com uma fronteira de versão explícita e documentação reproduzível.

## Decisão

Publicar recursos de negócio sob /api/v1/ usando DRF. Gerar OpenAPI com drf-spectacular. Liveness permanece em /health/live/, fora do contrato de negócio e sem consultar dependências. Readiness fica em NEG-13.

## Consequências

Schema e Swagger são públicos em desenvolvimento; em produção ficam desativados ou exigem usuário staff autenticado quando habilitados. Mudanças incompatíveis exigirão uma decisão de versão. Autenticação de negócio fica em NEG-2.
