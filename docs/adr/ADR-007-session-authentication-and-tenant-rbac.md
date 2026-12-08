# ADR-007: Session Authentication and Tenant RBAC

Status: aceito

Data: 2026-12-08

## Contexto

O NEG-18 conecta uma identidade global aos recursos tenant-scoped do NEG-17.
O frontend previsto é uma aplicação web de primeira parte, na mesma origem
ou atrás de reverse proxy. UUID, TenantContext e privilégios globais Django
isoladamente não autorizam uma organização.

## Decisão

Usar Django authenticate/login/logout, SessionAuthentication do DRF e sessões
no PostgreSQL. Preservar User, sua PK inteira e sua migration inicial. O
username permanece global e as senhas usam hash e validadores Django.
Não existe registro público, recuperação de senha ou gerenciamento de usuários.

Cookie de sessão HttpOnly, SameSite=Lax, Secure em produção e duração
configurável de oito horas. Login rotaciona a sessão, inclusive ao repetir
login da mesma identidade, e Django rotaciona o token CSRF. Logout invalida
a sessão persistida. JSON nunca contém identificador de sessão.

O adapter de autenticação retém, por requisição, a instância de User que o Django
efetivamente autenticou, incluindo backend e estado da senha. Antes de criar a
sessão, revalida User ativo e compara os session auth hashes com o mecanismo de
comparação em tempo constante do Django. Uma mudança nesse intervalo rejeita o
login com o mesmo 403 genérico. login recebe a instância verificada original,
nunca a linha recém-consultada: se a senha mudar depois dessa revalidação,
a sessão contém o hash do estado antigo e o Django a invalida na próxima
requisição. Hashes permanecem exclusivamente na infraestrutura de autenticação,
sem atravessar ports de aplicação, respostas HTTP ou logs.

Membership é entidade Python imutável, com UUID, user_id inteiro positivo,
tenant_id UUID, role MANAGER/OPERATOR, status ACTIVE/INACTIVE e timestamps UTC.
Novos vínculos são ativos; não existe operação normal de exclusão, transferência,
promoção ou reativação nesta entrega. Persistência usa FKs PROTECT, unicidade
(tenant, user), checks de role/status e índices (user, status)/(tenant, status).
A migration 0002 é aditiva, depende das duas migrations iniciais e usa literais.

A matriz RBAC é estática e deny-by-default. Ambos os papéis podem listar e ler
credores; somente MANAGER pode criar/alterar credores, listar/gerenciar vínculos
e ler auditoria. As últimas três permissões são apenas declarações: os endpoints
de Membership e auditoria pertencem a NEG-19 e NEG-20. Roles desconhecidas
e ações desconhecidas são negadas. is_staff/is_superuser não criam vínculos.

ResolveAuthenticatedContext recebe a PK autenticada pelo servidor, valida
UUID antes de consultar e usa um port que verifica conjuntamente User,
Membership e Tenant ativos no PostgreSQL. Autoriza a ação e somente então
constrói TenantContext(tenant_id, actor_id=user_id). Roles do cliente nunca
entram nessa decisão. Não existe tenant padrão, cache de permissões, ContextVar
de escopo nem autorização baseada em X-Tenant-ID. O caminho operacional interno
do NEG-17 permanece separado e continua autorizado pelo acesso ao ambiente.

Domain/application não importam Django, HTTP ou adapters. Ports retornam
entidades/resultados tipados, nunca QuerySets. A fronteira de composição
authorized_operation integra identity e tenancy na infraestrutura; as views
compõem os casos de uso. CreditorRepository mantém os métodos anteriores e
adiciona atualização atômica e paginação no banco. UpdateCreditor valida todos
os campos pela entidade antes de persistir; atualizações equivalentes preservam
updated_at. Listagens usam external_reference/id e limite máximo 100.

## CSRF e frontend

GET auth/csrf é anônimo, gera token mascarado e cookie oficial Django e impede
cache. Login usa csrf_protect explicitamente no dispatch, pois autenticação
de sessão DRF não exige CSRF para um usuário anônimo. Nenhum csrf_exempt foi
adicionado. Logout e escritas de credores usam a checagem de SessionAuthentication.

O cliente envia cookies e X-CSRFToken, obtém novo token após login e nunca lê
o cookie HttpOnly de sessão. Mesma origem é o fluxo suportado; não foi habilitado
CORS com credenciais. Se necessário, origens HTTPS confiáveis devem ser
configuradas explicitamente. SameSite não substitui validação CSRF. Não há
expiração deslizante configurada: a sessão expira após o prazo de autenticação.

## Rate limiting e proxies

Somente login usa Redis compartilhado, inclusive em desenvolvimento. Sem Redis,
login retorna 503, sem fallback LocMem. Antes de authenticate, um script Lua
incrementa dois contadores e define TTL atomicamente. Todas as tentativas com
payload válido e CSRF válido consomem ambas as cotas, inclusive sucessos e
tentativas já limitadas. A janela começa na primeira tentativa e não desliza.
Padrões: 5 por identificador e 30 por origem, em 300 segundos. A comparação
nega a tentativa seguinte à cota; TTL inferior a um segundo ainda bloqueia e
retorna Retry-After mínimo de um segundo. Reinício/evicção do Redis reinicia cotas.

Identificador de limitação usa strip/casefold; o username original é preservado
para autenticação Django. Chaves contêm HMAC-SHA256 separado por tipo e prefixo
do ambiente, sem username/IP bruto. LOGIN_RATE_HMAC_KEY permite segredo próprio;
na ausência, usa derivação com salt específico a partir de SECRET_KEY. Rotacionar
esse segredo reinicia o espaço de contadores. Redis não recebe credenciais.

Origem é exclusivamente REMOTE_ADDR. X-Forwarded-For é ignorado. Não foi
implementada lista de proxies confiáveis: atrás de proxy, a cota de origem será
compartilhada pelos clientes daquele proxy. A infraestrutura deve restringir
acesso direto, terminar TLS e dimensionar a cota; não habilitar interpretação
de headers de cliente sem uma decisão explícita de confiança. Há risco residual
de indisponibilidade temporária de contas legítimas por abuso da cota por conta;
as janelas curtas e configuráveis limitam a duração, sem bloqueio permanente.

## Revogação e concorrência

Toda requisição reconsulta PostgreSQL. Leituras validam autorização no início;
uma leitura já iniciada pode terminar durante uma revogação concorrente. Não há
promessa de revogação retroativa de dados já lidos.

Escritas HTTP mantêm transaction.atomic envolvendo autorização e caso de uso.
Uma checagem preliminar de autorização ocorre antes dos locks para rejeitar
chamadas já não autorizadas sem bloquear a linha de outro tenant. Essa checagem
é apenas antecipação de negativa: nunca substitui a revalidação transacional.
Ordem de locks: Tenant, User, Membership, recurso de negócio. Após adquirir
os locks, o resolver reconsulta os estados persistidos e autoriza a ação. Esse
é o ponto de autorização; os locks permanecem até commit/rollback de toda a
escrita. Revogação confirmada antes desse ponto bloqueia a escrita. Uma revogação
que chega depois espera a escrita confirmar; não confirma antes dela.

NEG-19 deve reutilizar essa ordem nas mutações de Membership; desativação global
de User também precisa respeitar a ordem quando compuser operações multirow.
O lock do tenant continua compatível com suspensão e repositories anteriores.
Não existem chamadas Redis ou autenticação de rede dentro dessas transações.
O custo é serializar escritas dentro do tenant; transações devem ser curtas.

Bootstrap exige acesso operacional, User já existente/ativo, tenant ativo e
actor_ref declarado. Não altera senhas. Sob lock, cria somente o primeiro
Manager; um vínculo MANAGER ACTIVE existente é idempotente, sem evento duplicado.
Operator/inativo nunca é promovido/reativado implicitamente; outro Manager
ativo impede provisionar um novo. A constraint e o lock serializam concorrência.

## Erros e auditoria provisória

Erros usam {code, detail}. Credenciais inválidas/inativas/inexistentes: 403
equivalente. Sessão ausente, CSRF inválido, role insuficiente, Membership
ausente/inativa, tenant inexistente/suspenso: 403. O acesso ao tenant não revela
qual estado causou a negativa. Credor externo e ausente: 404 equivalente, com
consulta exclusivamente scoped. Validação: 400; duplicidade: 409; cota: 429 com
Retry-After; indisponibilidade Redis: 503. Exceções inesperadas não viram 400.

Eventos JSON registram login aceito/rejeitado/limitado, logout, negativas por
Membership/role/escopo, bootstrap e alterações/criações de credores. Sucessos
de mutações são emitidos com on_commit. actor_id HTTP vem da sessão; actor_ref
CLI é explicitamente não verificado e nunca se converte em actor_id. Credenciais,
cookies, tokens, IP/username de tentativa e payloads não entram nos eventos.
NEG-20 poderá conectar persistência nesses pontos, sem tabela AuditEvent agora.

## Alternativas, limites e validação

JWT acrescentaria armazenamento/rotação/revogação de tokens sem benefício para
este frontend de primeira parte. Não implementar JWT, OAuth, SSO ou MFA agora.
Permissões Django globais e roles no cookie/body não representam RBAC por tenant.
Cache de Membership dificultaria revogação imediata entre requisições.

Sem RLS, ORM/SQL privilegiado pode ignorar os ports e alterar identificadores.
O controle de acesso ao ambiente permanece necessário. Logs não são auditoria
persistente; retenção e coleta pertencem à operação. Sessões exigem banco
disponível; Redis indisponível impede novos logins, mas não invalida sessões.

Testes puros cobrem matriz, entidade e ports; integração usa cookies reais com
CSRF habilitado. Testes Redis usam serviço dedicado; concorrência usa PostgreSQL,
conexões independentes e observação de locks. SQLite não comprova esses locks.
Migrações são verificadas em banco vazio e sobre dados sintéticos anteriores.
OpenAPI mantém a política anterior de acesso restrito em produção.
