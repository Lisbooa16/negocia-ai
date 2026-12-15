# NEG-8 — Correções do review da PR #27

Data: 15/12/2026. Base revisada: `95323f5`, branch
`feature/NEG-8-payment-management`. Review fornecido integralmente pelo usuário.
Trabalho e validação locais, sem push, publicação no GitHub, CI, merge ou Jira.

## Resultado por apontamento

| Apontamento | Correção | Evidência comportamental |
| --- | --- | --- |
| P1: quitação após divergência anterior | `consolidated` verifica divergências de todo o acordo antes de propor transição. A autoridade persistida mantém sua validação adicional. O último pagamento exato é preservado; a quitação fica bloqueada. | Estorno da primeira parcela seguido pelo pagamento de todas as restantes: todos os fatos/alocações/PAID preservados, nenhum SETTLED ou hold indevido. |
| P1: orçamento compartilhado | `PaymentQueryRecovery` tem tentativas, agenda, lease, token e geração próprios. `recover_payments transactions` consulta esse trabalho, sem filtrar pelo orçamento de emissão. | Emissão com oito tentativas, lease e agenda futuros não impede descobrir, alocar e reconhecer pagamento pelo reader. |
| P1: retomada autorizada | Comando interno restrito `resume_payment_query`, geração esperada, orçamento esgotado, lease vencido, referências de autorização/operador e registro imutável `PaymentQueryResume`. | Retomada válida, repetição obsoleta, escopo/geração/referência inválidos, lease ativo, rollback de auditoria e guards SQL. |
| P2: critérios diferentes de atraso | `effective_overdue` é usado pelo scheduler e pela consolidação. A data exige ausência dos mesmos bloqueios financeiros para constituir evidência de atraso. | Parcela vencida com cobrança ambígua: scheduler adia e pagamento de outra parcela não declara OVERDUE por data. |
| P2: identidade em eventos não financeiros | Validação comum de conta/tenant/credor/referência/ID externo antes da mutação, incluindo EXPIRED, CANCELLED e REVERSED. Referências desconhecidas e inconsistências são preservadas com motivo e retomada limitada. | ID externo incorreto deixa status, versão, Pix e identidade da cobrança intactos; evento permanece pendente para análise. |
| P3: bloqueio global | SQL correlaciona referência conhecida à obrigação/acordo. Referência desconhecida bloqueia conservadoramente contas do mesmo credor verificado, preservando segurança sem paralisar outros credores do tenant. | Inbox pendente da primeira obrigação não impede emissão ou atraso comprovado de outra obrigação. Referência desconhecida mantém bloqueio conservador. |
| P3: cobertura crítica | Testes de regressão e negativos para os novos fluxos e fencing. Um mock global de configuração foi substituído por fixture com configuração realmente ausente. | `tests/integration/payments/test_pr27_review.py` e testes de falhas/fronteiras atualizados. |

## Precisões sobre o diagnóstico

A versão original já recusava divergências em `PersistedPaymentAuthority`. Assim,
o cenário P1 não necessariamente conseguia persistir SETTLED; o erro surgia durante
a transição e podia desfazer o último fato/alocação junto com o processamento.
A correção antecipa essa decisão na consolidação, preservando o dinheiro recebido
e concluindo a inbox, sem usar a ausência de quitação como razão para rollback.

Uma obrigação efetivamente vencida pode provar OVERDUE mesmo havendo outra
obrigação ambígua. A obrigação ambígua não é marcada vencida. Se somente a obrigação
ambígua aparentar atraso, nenhuma transição é autorizada. Pendência impede também
regularização/quitação quando o escopo financeiro do acordo não estiver resolvido.
O evento que está sendo conciliado é excluído apenas dessa avaliação de pendência,
na mesma transação e sob lock Tenant-first; os demais eventos permanecem verificados.

Fatos de workers antigos continuam passando por deduplicação e validação financeira.
O token impede que o worker antigo sobrescreva o agendamento/lease de outro worker.
Emissão e consulta não compartilham token ou orçamento. A retomada só amplia o
orçamento de leitura; não emite, substitui, cancela, reembolsa ou altera fatos.

## Persistência e operação

Migration aditiva `0015_paymentqueryrecovery_paymentqueryresume`: uma linha de trabalho
por cobrança, FK composta de tenant/cobrança, limite de oito tentativas por geração,
índice de agenda, autorização append-only e guard contra troca de identidade,
reset sem geração/autorização e perda de evidência por reversão. Cobranças existentes
iniciam a consulta independente sob demanda; não se copia o orçamento já consumido.

O comando de retomada não é API de consumidor ou staff. Sua autoridade operacional
é o acesso restrito ao runtime. O operador deve possuir autorização externa e
registrar referências técnicas; não há verificação automática de tickets nem
aprovação financeira criada pelo comando. Procedimento completo no
[runbook](NEG-8-runbook.md); decisões atualizadas no
[ADR-027](adr/ADR-027-recoverable-payment-management.md).

Os gates reais continuam indisponíveis. Não se aprovou fornecedor, carência,
baixa de dívida, compensação, resolução de divergência ou liberação de hold.

## Validação local

Código congelado no commit `838123c`. O runner Linux verificou SHA-256 dos 657
arquivos Python de src/tests antes da execução integral. Python 3.11.1 e dependências
travadas, PostgreSQL 17 e Redis 7.4 locais, dados sintéticos e bancos/Redis dedicados.

| Verificação | Resultado |
| --- | --- |
| Regressão integral | **3.728 aprovados em 1.684,712 s (28 min 04 s), zero falhas, erros ou skips; exit code 0.** |
| Pagamentos: integração + unitários | 262 aprovados em 192,97 s; inclui 22 casos novos do review. |
| Opt-in: benchmarks, races, migrações e recuperação | 12 aprovados em 38,50 s na imagem final. |
| Ruff lint/format | Aprovados; 733 arquivos conforme formatação. |
| mypy | Aprovado, 478 arquivos fonte. |
| pre-commit --all-files | Hooks aprovados, sem bypass. |
| Django check / makemigrations --check --dry-run | Sem problemas, nenhuma mudança de schema não gerada. |
| OpenAPI --validate --fail-on-warn | Aprovado. |
| Imagem de produção / migrations | Build local; migration 0015 aplicada em banco novo e reaplicação sem pendências. |
| Smoke | live/ready 200; UID 10001, tests ausentes e gateway/política padrão indisponíveis confirmados. |

As três execuções finais tiveram somente aviso de permissão do cache local do pytest
no container, sem falha de teste. As execuções exploratórias/interrompidas não contam
como aprovação: a primeira encontrou um mock global de ORM incompatível com a nova
consulta correlacionada e um erro de escopo na retomada; ambos foram corrigidos.
O teste de configuração ausente agora usa estado real. Os 657 hashes foram
conferidos novamente após o encerramento: nenhuma alteração em código/testes.

| Cobertura | PR revisada `95323f5` | Correção `838123c` | Variação |
| --- | ---: | ---: | ---: |
| Linhas global | 10.447/10.716 — 97,4897% | 10.573/10.843 — 97,5099% | +0,0202 pp |
| Branches global | 2.077/2.258 — 91,9841% | 2.108/2.288 — 92,1329% | +0,1488 pp |
| Combinada global | 96,5315% | 96,5730% | +0,0415 pp |
| Payments linhas | 98,3673% | 98,4467% | +0,0794 pp |
| Payments branches | 91,2000% | 92,5000% | +1,3000 pp |
| Payments combinada | 97,1525% | 97,4265% | +0,2739 pp |
| Agreements linhas / branches | 100% / 100% | 100% / 100% | Preservados |
| Negotiation linhas / branches / combinada | 96,5498% / 88,5057% / 94,7391% | 96,5498% / 88,5057% / 94,7391% | Preservados |

Branches globais também superam os 92,1158% da baseline NEG-7. Não houve exclusão
nova, redução de threshold, skip, remoção de assert ou teste. Migrations permanecem
fora da medição de linhas pela configuração original, com efeitos exercitados no
PostgreSQL real. Restam 21 branches de payments sem execução na suíte integral:
guardas de projeção inconsistente, escopo/intenção, tenant suspenso, autoridade
inválida, conta incompatível, falhas de comandos/outbox e retornos redundantes.
São limites de cobertura declarados; não se atribui a constraints cobertura que
não foi executada. Os novos caminhos de orçamento independente, retomada, fencing,
rollback de auditoria, identidade externa e bloqueio por escopo têm testes próprios.

Artefatos desta rodada em `.git/neg8/review-full/` (JUnit, cobertura, hashes, dados
de benchmark), review-target-final.log, review-optin-final.log, review-migrations.log,
review-schema.yml, review-production-build.log e docker-review-ready.json, separados
da entrega original. Os benchmarks são amostras sintéticas locais; a repetição valida
as asserções e não estabelece comparação de SLA com a medição anterior.

## Commits e conclusão

`838123c` — correções funcionais, migration 0015 e testes de regressão.
Documentação operacional, ADR, cards e este relatório são registrados em commit
documental separado na mesma branch. Nenhum push, PR, CI, merge ou escrita no Jira.
Os oito itens do checklist estão atendidos no escopo local; homologação financeira
real e validação de autorizações externas continuam fora desta entrega.

| Cenário | Queries original / revisão | Mediana pipeline por pagamento (ms) | Mediana / máximo lock→commit (ms) |
| --- | ---: | ---: | ---: |
| CASH | 156 / 160 | 274,744 | 26,443 / 107,620 |
| 12 parcelas | 1.542 / 1.557 | 211,028 | 27,175 / 97,354 |
| 24 parcelas | 3.054 / 3.081 | 211,185 | 26,925 / 103,805 |
| Entrada + 12 | 1.668 / 1.684 | 221,420 | 26,817 / 96,537 |

A medição original foi feita no Windows e a revisão no Linux local; não se infere
melhoria de latência dessa diferença. As queries incluem todas as fases do pipeline
e as novas verificações. Há no máximo 25 obrigações contratuais materializadas;
o histórico financeiro continua consultado no SQL, sem varredura global em Python.
