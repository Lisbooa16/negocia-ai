# ADR-005: Shared Database Multi-Tenancy

Status: aceito

Complementado pelo [ADR-006](ADR-006-contexto-explicito-de-tenant.md) no NEG-17:
os ports passam a exigir TenantContext; leitura de tenant suspenso é exclusiva
do caminho administrativo separado.

Data: 2026-12-08

## Contexto

Uma empresa contratante (Tenant) administra múltiplos credores (Creditor).
Precisamos persistir essas identidades sem introduzir autenticação, membership ou
entidades financeiras. O monólito preserva os limites hexagonais do ADR-002.

## Decisão

Usar PostgreSQL compartilhado, com tenant_id explícito e obrigatório nos ports de
credores. Tenant tem slug globalmente único; Creditor tem referência única dentro
do tenant. Identificadores UUID são imutáveis nas entidades Python frozen.
Não há operação de exclusão nos ports ou casos de uso. A FK usa PROTECT.
Suspender um tenant preserva seus credores e bloqueia cadastro e alterações
operacionais; leitura e reativação do tenant continuam disponíveis.

Slug: strip + lower, 1–100 caracteres ASCII alfanuméricos separados por hífens
simples. Referência externa: strip + casefold, 1–100 caracteres, primeiro
alfanumérico, demais ASCII alfanuméricos ou ponto, underscore e hífen. Não há
remoção de acentos ou conversão silenciosa de espaços internos. Nomes recebem
strip e limite de 255 caracteres. Datas são UTC com timezone.

A aplicação valida a entidade e verifica o tenant. A infraestrutura repete a
validação do tenant dentro de transaction.atomic, após select_for_update da linha
do tenant. Criação de credor, alteração de seu status e alteração de status do
tenant seguem a mesma ordem de lock. A checagem antecipada não decide o resultado
concorrente: decide o estado lido sob lock. Operações sobre o mesmo tenant são
serializadas; tenants diferentes podem prosseguir independentemente.

Constraints PostgreSQL asseguram slug único, referência composta única, FK e
status válidos. O índice (tenant_id, status) atende os filtros operacionais; o
índice da FK é desativado porque os dois índices compostos já começam por tenant.
IntegrityError de duplicidade é traduzido após rollback do savepoint, mantendo
utilizável a transação externa. A tradução exige SQLSTATE 23505 e o nome exato
da constraint no diagnóstico do psycopg; não consulta a existência de registros
para inferir a causa. No SQLite de bootstrap, exige o código de violação UNIQUE
e as colunas exatas. Violações de outras constraints continuam como IntegrityError.

Entidades são resultados tipados dos casos de uso; não criamos DTOs duplicados.
Management commands compõem ports e implementações, sem endpoints novos.
Eventos JSON registram ação, tenant_id, resource_id, resultado e timestamp;
sucessos são emitidos por on_commit, rejeições operacionais pela CLI. Não existe
ator autenticado nos comandos; não inferimos identidade de parâmetros da CLI.
Os comandos de mutação aceitam `--actor-ref`, identificador técnico opcional
declarado pelo operador, limitado a 100 caracteres ASCII sem espaços ou controles.
Os eventos incluem actor_ref (null se ausente) e actor_verified=false. Um
ContextVar na infraestrutura mantém esse contexto isolado por execução, sem
alterar entidades ou ports; o token é restaurado mesmo em falhas. O payload é
capturado antes de agendar on_commit para preservar a referência após o término
do comando. Identidade verificada exige autenticação futura e não pode ser
ativada por argumento da CLI.

A migration inicial de tenancy usa defaults literais, sem importar enums vivos
do domínio. A substituição de defaults enum por suas strings equivalentes não
altera o schema nem exige reaplicação em bancos já migrados. A migration inicial
do User permanece intacta.

## Alternativas consideradas

Banco por tenant e schema por tenant aumentariam isolamento físico, mas também
custo operacional e complexidade de migrations nesta fase. RLS poderá adicionar
uma defesa PostgreSQL futura; exige contexto transacional confiável de tenant e
será decidido junto à autenticação. Consultas prévias sem constraints ou locks
não asseguram integridade concorrente. Signals ocultariam as regras de negócio.

## Consequências, riscos e limitações

Os ports exigem escopo e o caso de uso retorna o mesmo erro para credor ausente ou
de outro tenant. Isso não substitui autorização de usuário (NEG-17/NEG-18).
ORM direto, SQL administrativo e ferramentas externas podem contornar regras do
domínio, inclusive imutabilidade e normalização; são acesso privilegiado. Não há
RLS, triggers ou proteção contra exclusão administrativa de tenants sem credores.
O bloqueio da linha pode limitar throughput de um tenant muito ativo. Transações
devem permanecer curtas. SQLite permite bootstrap, mas não prova locks; testes
concorrentes exigem PostgreSQL real, conexões independentes e sincronização por
barreira/observação de lock em pg_stat_activity, sem sleeps como prova de bloqueio.
Logs são provisórios, não uma trilha persistente de auditoria (NEG-20), e dependem
da coleta e retenção configuradas no ambiente. O logger de tenancy emite INFO no
console por padrão. A referência declarada do ator não estabelece identidade
verificada, autorização ou responsabilidade comprovada.
