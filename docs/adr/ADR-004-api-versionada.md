# ADR-004: API versionada

Status: aceito

Data: 2026-12-08

## Contexto

Contratos HTTP precisam evoluir com uma fronteira de vers?o expl?cita e documenta??o reproduz?vel.

## Decis?o

Publicar recursos de neg?cio sob /api/v1/ usando DRF. Gerar OpenAPI com drf-spectacular. Liveness permanece em /health/live/, fora do contrato de neg?cio e sem consultar depend?ncias. Readiness fica em NEG-13.

## Consequ?ncias

Schema e Swagger s?o p?blicos em desenvolvimento; em produ??o ficam desativados ou exigem usu?rio staff autenticado quando habilitados. Mudan?as incompat?veis exigir?o uma decis?o de vers?o. Autentica??o de neg?cio fica em NEG-2.
