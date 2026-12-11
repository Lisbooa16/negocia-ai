# NEG-27 — Cadastrar políticas de negociação

Data: 10/12/2026 (America/Sao_Paulo). Branch: `feat/NEG-27`.
Base: `develop`, commit `c527ed78bb68283914e94af59cef05646fae3555`.
Critérios conferidos no [Jira NEG-27](https://negocia-ai.atlassian.net/browse/NEG-27).

## Implementação e arquivos

O novo módulo `src/modules/policy/` contém domínio puro, ports, casos de uso,
adapters Django, migrations, serializers DRF e três operações HTTP. O cadastro
persiste identidade, V1 DRAFT e auditoria obrigatória numa transação única.
Políticas podem ter escopo geral de credor ou específico de carteira.
**Nenhuma política é aplicável enquanto não existir uma versão publicada.**

| Grupo | Arquivos criados/modificados |
| --- | --- |
| Domínio | policy.py, policy_version.py, policy_terms.py, selection_criteria.py, validation.py, exceptions.py |
| Aplicação | ports/policy_repository.py; use_cases/create_policy.py, get_policy.py, list_policies.py |
| Persistência | policy/infrastructure/django/apps.py, models.py, migrations/0001_initial.py, 0002_composite_foreign_keys.py; repositories/django_policy_repository.py |
| HTTP | policy/interfaces/api/serializers.py, views.py, urls.py |
| Validação compartilhada | modules/shared/domain/decimals.py, currency.py; wrapper compatível debts/domain/monetary_amount.py |
| Integração | config/settings/base.py, config/urls.py; identity/domain/permissions.py, identity/interfaces/api/errors.py |
| Auditoria | audit/domain/enums.py; nova migration audit/0012_remove_auditevent_audit_valid_target_and_more.py |
| Testes | tests/unit/policy/; tests/integration/policy/ |
| Documentação | README.md; ADR-016-negotiation-policy-foundation.md; este relatório |

`schema.yml` é gerado e validado localmente, mantendo o padrão existente de arquivo
ignorado no Git. Nenhuma migration histórica, configuração criptográfica ou job
do CI foi alterado. Arquivos `__init__.py` acompanham os novos pacotes necessários.

## Decisões e modelos

`NegotiationPolicy` é aggregate root frozen/slots com id, tenant_id, creditor_id,
portfolio_id opcional, external_reference normalizada, name, enabled e timestamps
UTC. A criação habilita a identidade, sem publicar condições. Não há port de
edição/exclusão; relacionamentos e referência permanecem estáveis nas operações
normais. Nome/referência rejeitam controles, formatação Unicode e surrogates.

`NegotiationPolicyVersion` contém UUID próprio, tenant/policy, version, status,
PolicyTerms, SelectionCriteria, prioridade, vigência, created_by, created_at e
published_at. A criação permite somente V1/DRAFT/publicação nula, com ator derivado
do contexto autorizado. A resposta omite a identidade do ator. `latest_version`
significa a revisão mais recente, não uma revisão vigente/publicada.

PolicyTerms e SelectionCriteria são VOs frozen/slots. Termos/critérios não aparecem
no repr da versão/aggregate. Percentuais 0..99,99 com min <= inicial <= max;
parcelas 1..24; mínimo por parcela positivo; entrada 0..99,99; primeiro pagamento
0..365 dias; oferta 1..168 horas; moeda BRL. À vista exige entrada mínima zero se
max_installments=1, sem aplicar mínimo de parcela à modalidade. Entrada futura é
pagamento adicional, não contado como parcela. Não há juros nem cálculo financeiro.

Critérios têm limites inclusivos opcionais de atraso (0..2^31-1) e saldo vigente
positivo Decimal(18,2), com mínimo <= máximo. Null significa sem limite. Prioridade
é inteira 0..1000 e explícita. Vigências opcionais exigem timezone HTTP, normalizam
UTC e validam fim > início. Publicação futura resolve início nulo; não há matching.

A extração mínima para `modules.shared.domain` preserva Currency e monetary_amount
nos caminhos originais de debts, incluindo InvalidFinancialError. Domain/application
permanecem sem Django/DRF. Ports são tipados e retornam aggregates/pages imutáveis.

## Constraints, índices e precisão

| Constraint | Garantia |
| --- | --- |
| policy_reference_unique | UNIQUE(tenant,creditor,external_reference) |
| policy_tenant_id_unique | Chave composta referenciável (tenant,id) |
| policy_version_unique | UNIQUE(policy,version) |
| policy_tenant_creditor_fk | Credor pertence ao tenant, inclusive escopo geral |
| policy_tenant_creditor_portfolio_fk | Carteira pertence ao mesmo tenant/credor |
| policy_version_tenant_policy_fk | Snapshot pertence ao mesmo tenant da identidade |
| policy_nonempty_name / policy_valid_reference / policy_timestamp_order | Identidade válida |
| pv_* CHECKs | Faixas finitas, ordem, entrada/parcelamento, BRL, ator, vigência e publicação |

FKs compostas são físicas, validadas, NOT DEFERRABLE, MATCH SIMPLE, ON UPDATE/DELETE
RESTRICT. FKs convencionais usam PROTECT. O credor continua obrigatório mesmo com
portfolio nulo. Constraints de publicação exigem campos não nulos explicitamente
para evitar aceitação por UNKNOWN em CHECK. Limites superiores rejeitam numeric NaN.

Índices: tenant/created_at/id, tenant/creditor/portfolio, tenant/enabled e unique
policy/version. O índice simples redundante em Version.policy foi omitido, pois o
unique já cobre seu prefixo. Listagem usa count, página SQL limitada com subquery
da última versão e carga em lote dos snapshots, sem N+1.

HTTP exige strings decimais sem expoente; rejeita bool, números JSON, NaN/infinito
e escala >2, sem arredondar. Canonicalização usa contexto Decimal local e retorna
duas casas. numeric(18,2)/(4,2) pode arredondar SQL direto antes de CHECK; a rejeição
de escala é uma garantia da aplicação, não de DML privilegiado.

## Endpoints, RBAC e isolamento

| Operação | Manager | Operator |
| --- | --- | --- |
| POST /api/v1/tenants/{tenant_id}/policies/ | Sim | Não |
| GET /api/v1/tenants/{tenant_id}/policies/ | Sim | Sim |
| GET /api/v1/tenants/{tenant_id}/policies/{policy_id}/ | Sim | Sim |

Permissões explícitas policy:create/list/read; User, Tenant e Membership ativos;
sessão administrativa, CSRF real, sem bypass superuser/staff. Sessão real de
consumidor não concede autoridade administrativa. O adapter também reautoriza
chamadas diretas, sem confiar na mera construção de TenantContext.

Filtros creditor_id/portfolio_id/enabled e offset/limit; padrão 0/20, máximo 100,
ordem created_at/id. Campos/filtros desconhecidos e filtros repetidos são rejeitados.
Ausência de portfolio_id inclui todos os escopos; não há filtro especial para
escopo geral. UUIDs externos/inexistentes retornam página vazia ou 404 equivalente.
Incompatibilidade entre pais autorizados e pais inativos retornam conflito 409.
Leituras históricas aceitam pais inativos, mantendo tenant ativo obrigatório.
Respostas são no-store/private e incluem X-Correlation-ID. PATCH/PUT/DELETE ausentes.

## Atomicidade, concorrência e auditoria

Ordem: Tenant → User → Membership → Creditor → Portfolio → Policy → PolicyVersion.
Autorização preliminar é repetida sob locks e a cadeia ativa é revalidada antes
das inserções. Nenhuma chamada externa ocorre enquanto locks estão mantidos.
Serialização por tenant preserva o protocolo existente e limita throughput local.

Root + V1 + `policy.create` SUCCESS obrigatório confirmam ou revertem juntos.
Falha em cada etapa e rollback externo liberam a referência para nova tentativa.
Somente a constraint específica de referência vira duplicidade/409; demais erros
de integridade são 503 sanitizados. Duas criações da mesma referência produzem uma
criação e um conflito; credores/tenants diferentes podem reutilizá-la.

Eventos usam alvo POLICY com UUID real, tenant/ator autorizados e correlation ID.
Metadados preservam somente source INTERNAL; sem nome, referência, valores, termos,
critérios, payload ou dados pessoais. Negações/falhas ocorrem após rollback, com
motivos controlados e sem targets externos. Falha na auditoria obrigatória impede
persistência; eventos de negação seguem a política best effort já existente.

Testes concorrentes usam conexões independentes, barriers/events e pg_stat_activity
com espera Lock observada. Cobrem mesma referência, credores/tenants distintos e
ambas as ordens de commit para inativação de credor/carteira, suspensão do tenant,
revogação/rebaixamento de Membership e desativação de usuário. Contagens de policies,
V1s e SUCCESS, targets e ausência de órfãos são verificadas.

## Validação

Baseline preservado: 1.794 testes, sendo 717 unitários e 1.077 integrações.
Foram adicionados **273 testes: 123 unitários e 150 integrações**. Total:
**2.067 testes — 840 unitários e 1.227 integrações**.

| Validação | Resultado real |
| --- | --- |
| uv sync --locked | Aprovado localmente e no CI |
| Django check | Aprovado localmente e no CI |
| makemigrations --check --dry-run | Nenhuma alteração pendente, local e CI |
| spectacular --validate --fail-on-warn | Aprovado sem warnings, local e CI |
| pytest tests/unit | 840 aprovados localmente, sem serviços; aprovado no CI |
| Integração focada inicial | 149 aprovados em PostgreSQL 17/Redis 7.4 isolados |
| Suíte completa com cobertura, CI Linux/Python 3.11.1 | 2.067 aprovados, nenhum skip, 208,92 segundos |
| Cobertura global de statements/branches | 96%; 5.860 statements, 165 não executados; 1.026 branches, 62 parciais |
| Cobertura policy | Domain/application/repositório/views: 100%; serializers: 99%, um ramo parcial |
| Ruff check e format --check | Aprovados localmente e no CI |
| Mypy | 315 arquivos sem erros, local e CI |
| pre-commit run --all-files | Todos os hooks aprovados, local e CI |
| Docker Compose isolado | Build, serviços saudáveis, migrations duas vezes, âncora CPF duas vezes, PostgreSQL/Redis e usuário UID 10001 verificados localmente |
| Docker Smoke Test no CI | Aprovado, inclusive indisponibilidade/restauração de Redis/PostgreSQL e healthchecks |

Os três jobs originais passaram no commit de implementação `776649e`:
Fast quality checks, Backend Validation e Docker Smoke Test. Evidência:
[execução 48684241650](https://github.com/Lisbooa16/negocia-ai/actions/runs/48684241650),
[PR #18](https://github.com/Lisbooa16/negocia-ai/pull/18).

O Compose local usa o projeto exclusivo `neg27-validation`, portas 18027/55427/
56327, volume próprio e credenciais/chave sintéticas. Execuções locais separadas
usam bancos e DBs Redis exclusivos, sem flushdb nem acesso a dados de produção.
Migrations foram exercitadas em banco vazio, upgrade populado até NEG-25 e dois
ciclos de reverse/reapply preservando histórico financeiro, ImportBatch, identidades,
sessões de consumidores, sessão administrativa, auditoria e FKs anteriores.

A primeira execução com cobertura no Windows sofreu access violation nativa no
processo Python durante coleta de lixo, antes de concluir. A validação com cobertura
foi transferida para Linux em contêiner Python 3.11.1, alinhado ao CI. A evidência
completa de cobertura acima é do CI. A tentativa Windows não foi contada como
sucesso nem atribuída a uma falha de assert da aplicação.

## Limitações e preparação para NEG-28

Não há publicação, nova revisão, edição, enable/disable HTTP, seleção, resolução de
conflitos, cálculo de descontos/entrada/parcelas, ofertas, acordos, pagamentos,
frontend, IA, RLS ou infraestrutura adicional. O catálogo/schema de PUBLISHED
prepara integridade futura, sem expor operação de publicação.

SQL privilegiado pode alterar snapshots ou constraints; imutabilidade é garantida
nas operações normais da aplicação, não WORM. SQLite não comprova integridade
composta/locks. Paginação por offset pode deslocar sob inserções e custa mais em
offsets altos. Não foi introduzido índice especulativo para seleção publicada.

NEG-28 deve manter identidade e snapshots anteriores, autorização/locks e auditoria
ao criar/publicar novas versões. NEG-29/30 consumirão limites tipados; NEG-31/32
implementarão elegibilidade por cadeia ativa, publicação/vigência e desempate
explícito. Nenhum DRAFT deve participar desses fluxos. Não realizar merge automático.
