# NEG-24 — Importar carteiras por CSV

Branch: `feat/NEG-24`. Base verificada: `origin/develop` no merge
`2d8d2f6d67ecc81e04763d20326437fb6e78c3a3`, contendo a revisão
`984261ddcd9e11facbce51f662c95830e505e2c5` do PR #15, já integrado.
Nenhum merge do NEG-24 deve ser realizado automaticamente.

PR: [#16](https://github.com/Lisbooa16/negocia-ai/pull/16).
Código da entrega inicial validado: `25dec03a85c73f7ea3e4eec933d87de95892cd28`.
A correção posterior de code review está descrita ao final deste relatório.

## Implementação e contrato

Importação síncrona v1, limitada, integralmente atômica, com deduplicação e
preservação dos saldos atuais. Python puro no domínio, ports na aplicação,
parser/HMAC/Redis/ORM na infraestrutura e adaptação HTTP no DRF. Reutiliza os
repositories de consumidores, contratos e dívidas; não cria caminhos de escrita
que dispensem invariantes, snapshot inicial ou auditoria obrigatória.

CSV UTF-8/BOM opcional, vírgula, LF/CRLF e aspas convencionais. Cabeçalho obrigatório:

```csv
cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date
```

BRL implícito, valores positivos decimais exatos e datas YYYY-MM-DD. Limites padrão
de 2 MiB, 1.000 registros, 1.024 caracteres por campo e 100 erros. Erros sanitizados
contêm somente linha física, campo e código; nenhum dado bruto. Campos extras,
controles, fórmulas, linhas internas vazias e duplicidade de dívida são rejeitados.

## Modelo, deduplicação e consistência financeira

ImportBatch imutável no domínio, persistido somente como COMPLETED. UUIDs do lote,
tenant, credor e carteira; chave normalizada, HMAC/versionamento, schema, contadores
distintos, ator e timestamps UTC. PostgreSQL impõe:

- `import_portfolio_key_unique`: tenant + carteira + chave.
- `import_tenant_portfolio_fk`: FK composta não diferível com RESTRICT nas duas direções.
- CHECKs de fingerprint, versão, chave, schema/status, ator, contadores e timestamps.
- `debts_created + debts_skipped = total_rows` e limites relativos dos demais contadores.

As sete FKs compostas anteriores e a exigência de V1 OPEN são preservadas por
migrations novas. Consumidores usam CPF normalizado e HMAC escopado por tenant.
Contratos e dívidas usam tenant + credor + referência normalizada. Nome cadastrado
e timestamps são preservados; nomes conflitantes dentro do arquivo rejeitam o lote.
Um contrato existente nunca troca de consumidor.

Dívidas equivalentes são ignoradas comparando contrato, carteira, valor original,
moeda, vencimento e saldo do snapshot V1 validado. Saldo atual, estado terminal,
versão e histórico permanecem intactos. V1 ausente/inválida retorna 503, sem reparo.
O CSV não chama UpdateDebtBalance nem reabre dívidas.

## Idempotência, segurança e atomicidade

Idempotency-Key obrigatório, escopado por tenant/carteira e protegido por constraint.
HMAC-SHA-256 usa a chave CPF já ancorada, com domínio exclusivo, versão, tenant,
carteira e bytes exatos. Comparação constante via compare_digest. Arquivo/fingerprint/
chave nunca entram em respostas ou auditoria. Não há inicialização/rotação automática.
BOM/newlines alteram identidade binária; uma nova chave continua deduplicando pelo domínio.

Parsing precede replay: arquivo inválido retorna 400; arquivo válido diferente sob
a mesma chave retorna 409; bytes iguais retornam 200 e batch original, sem eventos
de sucesso adicionais. Importação nova retorna 201. Rollback libera a chave.

Autorização preliminar, quotas e parsing ficam fora dos locks financeiros.
authorized_operation revalida Manager ativo sob locks de tenant, usuário e vínculo.
O lock por tenant serializa importações, cadastros, saldos e alterações de estado;
tenants distintos continuam independentes. Lookups são escopados e feitos em lote.
Todas as criações, snapshots, ImportBatch e auditoria import.complete compartilham
uma transação. Falhas são auditadas após rollback com contexto comprovado.

Redis tem namespace próprio, contadores atômicos e TTL: 10 tentativas/ator e
30/tenant/hora, incluindo replays. Falha retorna 503; quota retorna 429/Retry-After.
Upload usa handler exclusivo em memória, com limite durante leitura e sem spool.

## Endpoints e RBAC

| Endpoint | Permissão | Resultado |
| --- | --- | --- |
| POST `/api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/imports/` | Manager, debt:import, sessão/CSRF | 201 ou 200 replay |
| GET `/api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/imports/{batch_id}/` | Manager, debt:import:read, sessão | Resumo sanitizado |

Operator não importa nem lê relatórios; staff/superuser não têm bypass. Respostas
incluem no-store/private e X-Correlation-ID. OpenAPI descreve multipart binário,
header obrigatório, relatórios, limites e respostas 400/403/404/409/413/429/503.

## Arquivos

- Domínio: import_batch, import_row e import_errors.
- Aplicação: ports csv_parser/import_repository e use cases import_portfolio/get_import_batch.
- Infraestrutura: parser, upload handler, fingerprinter, limiter e DjangoImportRepository.
- Persistência: ImportBatch; debts migrations 0008/0009; audit migration 0009.
- Interfaces: import_serializers/import_views e rotas no debts.
- Segurança/configuração: permissões Manager, catálogo audit e handler de erros, settings/imports.
- Documentação: README, .env.example, ADR-014 e exemplo sintético CSV.
- Testes: parser/domínio/configuração/HMAC; API/segurança/constraints/migrations;
  concorrência com evidência PostgreSQL e desempenho de 100/1.000 linhas.

## Evidências de validação

Ambiente local: Python 3.11.1, PostgreSQL 17.12 e Redis 7.4.12 reais, em projeto
Docker isolado `neg24-validation`. Bancos e portas exclusivos. Unitários sem serviços.

| Verificação | Resultado observado |
| --- | --- |
| uv sync --locked | Aprovado |
| manage.py check | Sem problemas |
| makemigrations --check --dry-run | Nenhuma alteração pendente |
| spectacular --validate --fail-on-warn | Aprovado; arquivo multipart binário |
| pytest tests/unit | 620 aprovados |
| pytest tests/integration | 923 aprovados; PostgreSQL e Redis reais |
| Testes dedicados iniciais NEG-24 | 60 aprovados |
| Concorrência/desempenho, incluindo cadastros individuais | 23 aprovados |
| Ruff check / format | Aprovados |
| Mypy | 248 arquivos sem erros |
| pre-commit --all-files | Todos os hooks aprovados |
| Compose isolado build/up/healthchecks | Aprovado |
| Migrations e inicialização CPF executadas duas vezes | Aprovadas; readiness 200 |
| pytest --cov=src --cov-branch --cov-report=term-missing, local | 1.536 aprovados no snapshot anterior, 95% |
| CI final, código 25dec03 | 1.546 aprovados; cobertura global com branches de 96% |
| Fast quality checks / Backend Validation / Docker Smoke Test | Três jobs aprovados |

Evidência remota: [Backend CI #42](https://github.com/Lisbooa16/negocia-ai/actions/runs/48639634945).
O job Backend Validation executou a suíte final em 146,44 s, sem falhas ou skips.
São 620 unitários e 926 integrações. O relatório de cobertura do CI registrou
4.509 statements, 148 statements não cobertos, 766 branches e 40 branches parciais,
com resultado global arredondado de 96%. Migrations e OpenAPI também passaram no CI.

Coleta antes da revisão P2: 1.546 testes, 152 novos sobre o baseline 1.394 (83 unitários e
69 de integração). Os cenários cobrem preservação financeira até versão 3 e estados
terminais, replay por outro Manager, rollback após cada inserção, quota Redis real,
FK/uniqueness/CHECKs, reverse/reapply sobre dados NEG-26 e concorrência com inspeção
de locks. Os testes dedicados foram repetidos conforme ajustes de testes e medição.

## Desempenho medido

Medição do commit financeiro (inclui autorização, consultas, criações e auditoria),
em Windows/Docker com serviços acessados por 127.0.0.1. Sem meta artificial de latência;
outras suítes também estavam em execução. Query log ampliado somente no teste para
evitar o limite de 9.000 entradas do Django. Cada linha possui consumidor/contrato distintos.

| Linhas novas | Queries | Tempo |
| --- | --- | --- |
| 100 | 2.317 | 5,487 s |
| 1.000 | 23.017 | 50,223 s |

Há custo linear alto pela composição dos adapters e auditorias existentes. Não
extrapolar esses tempos para produção. Dimensionar timeout HTTP e contenção por
tenant com medições da infraestrutura de destino antes do piloto.

## Limitações

MVP síncrono: sem fila, Celery, XLSX/ZIP, storage externo, processamento parcial,
correção cadastral, atualização de saldo ou reabertura. O limite de 1.000 linhas
permanece um teto de segurança; lotes maiores exigem arquitetura assíncrona e
storage temporário controlado. A transação pode bloquear outras escritas do tenant.
O proxy deve limitar o corpo multipart a 2.162.688 bytes por padrão. Rotação HMAC
precisa de desenho conjunto para identidades e replays antigos. SQL privilegiado
ainda pode contornar imutabilidade; não há RLS/triggers. SQLite não comprova a
integridade física PostgreSQL. Não há declaração de conformidade integral LGPD.

Execuções locais iniciais usaram localhost, causando tentativas IPv6 antes da porta
IPv4. Foram substituídas por execuções finais via 127.0.0.1. Uma limpeza automática
de banco descartável excedeu o statement_timeout de 2 s e deixou esse banco de teste
inválido; somente o banco descartável criado para a validação foi recriado. Nenhum
banco existente do projeto foi removido.

Uma repetição adicional após o reforço do parser foi interrompida pela ausência
dos containers locais (connection timeout), depois de a suíte de 923 integrações
e a execução completa de 1.536 testes terem passado. Os três novos cenários de
integração e a revisão final foram comprovados pelo CI remoto: 1.546 aprovados.
A cobertura local desse snapshot anterior foi 95%; o CI Linux final registrou 96%.
Não interpretar a execução local interrompida como sucesso ou falha funcional.

## Code review — quota de negócio após CSRF

Corrigido o apontamento P2: ImportView.initial primeiro executa autenticação,
permissões e CSRF do DRF. Somente POST prossegue para autorização de tenant,
verificação da carteira e consumo da quota Redis. GET, HEAD, OPTIONS, usuários
sem autorização e POST com CSRF ausente/inválido não consomem quota.

O upload handler limitado continua instalado em initialize_request, antes de o
CSRF poder interpretar multipart. O parsing de conteúdo CSV permanece depois da
quota e fora dos locks financeiros. Proteção de ingresso anterior ao CSRF deve
usar um limite separado; a quota de negócio não representa essa proteção.
POSTs autorizados e replays continuam consumindo uma tentativa cada.

Foram adicionadas 11 regressões em test_csv_import_quota_order.py. A execução local
com PostgreSQL 17/Redis 7.4 reais aprovou 78 testes relacionados à importação em
27,54 s. Também passaram Mypy (248 arquivos), Django check, ausência de migrations
pendentes e validação OpenAPI. README e ADR-014 foram alinhados à ordem corrigida.

A suíte passa a ter 1.557 testes: 620 unitários e 937 integrações, totalizando
163 testes novos sobre o baseline NEG-26 (83 unitários e 80 integrações).
A validação integral da revisão está nos [checks do PR #16](https://github.com/Lisbooa16/negocia-ai/pull/16/checks).
As medições financeiras anteriores permanecem como evidência histórica; esta
correção altera a ordem de admissão HTTP, sem otimizar a transação de importação.
