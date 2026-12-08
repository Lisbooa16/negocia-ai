# ADR-006: Contexto explícito de tenant

Status: aceito

Data: 2026-12-08

## Contexto

O NEG-17 evolui o ADR-005: identificadores em consultas isolam registros, mas
precisamos de um contrato obrigatório e reutilizável que falhe fechado antes de
acessar recursos. Autenticação e Membership pertencem ao NEG-18.

## Decisão

`TenantContext` é um dataclass frozen/slots em application, sem Django ou HTTP.
Exige `tenant_id` do tipo UUID, sem tenant padrão. `actor_id` aceita a PK inteira
positiva do User ou None, sem roles ou permissões. Contextos são propagados por
argumento: nenhum global, thread-local, middleware ou ContextVar escolhe o tenant.
O ContextVar anterior continua exclusivo da auditoria operacional declarada.

`require_context` rejeita ausência, seletores UUID/string ainda não convertidos
em contexto e atributos inválidos antes de qualquer consulta. Construir o objeto
valida sua estrutura, não existência, estado persistido, autenticação ou acesso.
Um contexto construído diretamente não evita as verificações do tenant nos casos
de uso e repositories. Não há certificado de resolução nem autorização fictícia.

`ResolveOperationalContext` é uma fronteira de aplicação para código interno e
management commands autorizados pelo acesso ao ambiente. Recebe UUID ou string,
valida formato antes de consultar, busca o tenant e exige ACTIVE. Emite contexto
com `actor_id=None`; `--actor-ref` não é convertido em identidade autenticada.
Não existe integração dessa resolução operacional com requisições HTTP.

Todos os métodos de `CreditorRepository` exigem `context: TenantContext` sem
default. Criação rejeita entidade de outro tenant antes de consultar ou persistir,
revalida a entidade e grava o tenant do contexto. Não há operação para mover o
credor. Consultas, referências externas, filtros e atualizações usam escopo
centralizado em `creditor_scope`, helper interno que retorna QuerySet filtrado.
Os ports retornam entidades/listas; nunca QuerySets ou um acesso ORM genérico.
Leituras normais também exigem tenant existente e ativo. Listagens preservam
ordem por external_reference e id e o filtro de status.

Escritas preservam atomic, lock da linha do tenant, checagem ACTIVE sob lock,
constraints, classificação de IntegrityError por SQLSTATE/constraint e eventos
de sucesso após commit. O contexto não é cache de status: suspensão posterior à
resolução impede a escrita quando o lock for adquirido. Leituras validam status
no início da operação, sem prometer serialização com suspensões concorrentes.

Credor ausente ou externo ao contexto produz exatamente
`CreditorNotFoundError("Creditor not found")`, sem detalhes de outro tenant.
Tenant ausente/suspenso tem exceções próprias somente nas fronteiras internas;
o futuro adaptador HTTP deve impedir que elas revelem tenants não autorizados.

## Leitura administrativa

`ListCreditorsForAdministration` e o port separado
`AdministrativeCredorReader` (nome no código: `AdministrativeCreditorReader`)
permitem apenas listagem operacional, inclusive de tenant suspenso. Exigem
contexto explícito e tenant existente, usam o mesmo helper de escopo e não
oferecem escrita ou leitura global. O comando existente `list_creditors` é esse
caminho administrativo, autorizado pelo ambiente. Os comandos de criação e
alteração de credor usam a resolução operacional ACTIVE. CreateTenant e
ChangeTenantStatus permanecem operações administrativas da plataforma.
Não há booleano de bypass nos fluxos normais, privilégios Django automáticos ou
parâmetro de requisição que habilite esse caminho.

## Integração futura com NEG-18

Nas futuras URLs `/api/v1/tenants/{tenant_id}/creditors/` e
`/api/v1/tenants/{tenant_id}/creditors/{creditor_id}/`, o UUID será apenas seletor.
O adaptador deverá autenticar usuário, validar seletor e tenant, verificar
Membership ativa, papel e autorização da operação e somente então construir
`TenantContext(tenant_id, actor_id=user.pk)`. Não há resolver autenticado nesta
entrega, porque nenhum consumidor concreto existe antes dessa implementação.
Um actor_id preenchido, request.user, is_staff, is_superuser ou X-Tenant-ID
isoladamente não autoriza a operação.

O contrato HTTP esperado é 403 para ausência de acesso ao tenant, com resposta
que não permita distinguir tenant inexistente de tenant não autorizado; depois
da autorização do contexto, 404 idêntico para credor inexistente ou externo.
Não foram criados endpoints de negócio, Membership, JWT ou RBAC.

## Relacionamentos, workers e cache

Novas entidades devem derivar tenant_id do contexto e localizar cada referência
tenant-scoped pelo mesmo contexto, rejeitando divergências antes da escrita.
Uma futura dívida de A não poderá usar um credor de B. Quando houver múltiplas
referências tenant-scoped, avaliar constraints compostas (tenant_id, resource_id)
e FKs correspondentes, ou outro mecanismo de integridade no PostgreSQL, além da
validação de aplicação. Não foram criadas entidades financeiras demonstrativas.

Workers futuros devem receber tenant_id explicitamente e validar novamente tenant
e autorização apropriada no momento de execução, sem herdar contexto implícito
da requisição. Chaves Redis futuras seguirão
`negocia:{environment}:{tenant_id}:{resource}:{identifier}`. Cache não será fonte
de verdade de permissões. Não foram implementados Celery ou cache de credores.

## Limitações e validação

ORM direto, bulk_create, update administrativo e SQL bruto podem contornar os
ports e alterar tenant_id; são acesso privilegiado, que deve ser controlado.
O helper filtrado não é uma garantia absoluta. Sem RLS, um novo adapter incorreto
ou código privilegiado comprometido ainda pode acessar dados de outros tenants.
Os testes estáticos de imports verificam direção de dependências, não segurança
absoluta nem SQL em execução. Não foram modificadas migrations ou constraints.

Testes usam dois tenants e referências repetidas, verificam ausência de consultas
em contexto inválido e conferem diretamente os dados após escritas rejeitadas.
Testes concorrentes executam em PostgreSQL real com conexões independentes,
barreiras e observação de locks, cobrindo suspensão contra criação/alteração,
duplicidade e contextos simultâneos. SQLite não comprova locks.
