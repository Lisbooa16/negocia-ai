# NEG-39 — Elegibilidade

Avaliação autenticada da sessão, resolução da política corrente e gate de acordos
tipado NONE/ACTIVE/UNAVAILABLE. Runtime compõe UNAVAILABLE; somente testes injetam
fonte sintética local. Não há tabelas fictícias ou chamadas externas sob locks.
UNAVAILABLE persiste decisão técnica e HTTP retorna 503; nunca autoriza oferta.

Seleção SQL extraída para `policy/infrastructure/repositories/candidate_selection.py`.
Staff mantém authorized_operation, Membership, policy:resolve e auditoria originais.
Consumidor usa reautenticação NEG-25. Nenhum TenantContext ou ator staff fabricado.
Precedência e conflitos continuam exclusivamente em PolicyResolver.

Decisões append-only com motivo controlado, saldo/version, política quando
selecionada, UTC/data comercial e verificação do ator. ELIGIBLE move somente OPEN
para ELIGIBILITY_CHECKED. Reavaliação não regride estado. Consumidor continua vendo
somente dívida OPEN e cadeia ativa conforme NEG-25; dívida oculta é 404 antes de
qualquer detalhe comercial. Clock/snapshot inconsistente falha fechado.

Migrations negotiation 0003/0004 e audit 0017; vínculos compostos de decisão com
sessão, verificação, saldo e versão de política, NOT DEFERRABLE/RESTRICT; trigger
append-only. Primeira aplicação encontrou unique composto ausente no pai de
policy_version; corrigido antes do commit e migrations reaplicadas em banco novo.

Validação: 211 testes de negociação aprovados em PostgreSQL 17/Redis 7.4, 26,84 s;
inclui regressão dos 21 novos da NEG-38 e pricing anterior. Seis integrações novas
provam gate NONE/ACTIVE/UNAVAILABLE, default de produção, ausência e conflito.
Aviso no teardown Windows: statement timeout ao remover banco de testes; nenhum
teste falhou. Mypy anterior à composição de ofertas: 374 arquivos sem erros.
Regressão policy completa em execução separada Linux; resultado pendente.

Pendentes para aceite integral: matriz concorrente de saldo/publicação/revogação,
upgrade populado/reverse e medições de queries. CI, cobertura e Docker finais
pendentes. NEG-46 deverá implementar fonte real local e estado externo confiável;
o bloqueio público permanece obrigatório. Commit referenciado pelo histórico Git.
