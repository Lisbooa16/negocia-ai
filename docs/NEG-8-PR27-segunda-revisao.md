# NEG-8 — Segunda revisão da PR #27

Data: 15/12/2026. Base: `0765333`, branch `feature/NEG-8-payment-management`.
Review e traceback fornecidos pelo usuário. Sem consulta de CI ou escrita externa.

## Teste intermitente de privacidade

`test_selection_immutable_private_and_derived` procurava a substring `4500` em uma
representação que também contém UUIDs aleatórios. Um UUID pode conter esses dígitos
sem que o valor financeiro tenha sido exposto; o traceback fornecido demonstra
essa colisão. O campo outstanding_amount já é privado no repr de produção.

O teste agora verifica a ausência do nome do campo, do valor completo `4500.00` e
de sua representação Decimal. Quatro regressões forçam UUIDs contendo `4500`, uma
em cada identidade, e conferem que os identificadores permanecem visíveis enquanto
o valor financeiro não aparece. A imutabilidade e os demais asserts permanecem.
Não se ocultaram IDs em produção nem se removeu a verificação de privacidade.

Commit isolado: `90d0f97`. Os 1.752 testes unitários passaram; o grupo específico
de candidatos passou com 68 casos após a verificação adicional do valor completo.

## Consolidação após encerramento de pendência

PaymentConsolidationWork é um trabalho persistente e único por acordo. O pagamento
exato persiste o trabalho e tenta consolidar com as evidências disponíveis. Uma
pendência que impede quitação deixa o pagamento PAID, seu fato/alocação preservados
e o trabalho PENDING. Ao concluir um evento relevante não financeiro, a inbox grava
DONE e reenfileira a avaliação na mesma transação, sem depender de on_commit.

O comando interno `recover_payments consolidations --limit 100 [--cursor UUID]`
seleciona uma página e reavalia cada acordo sob Tenant-first. Usa alocação real e
PersistedPaymentAuthority, mantendo todas as verificações da consolidação comum.
Quitação, SettlementHold, auditoria, outbox e conclusão do trabalho são atômicos.
Reexecução não duplica transição, pagamento ou hold. Um processo interrompido pode
ser retomado por outro worker; nenhuma rede ocorre durante esse trabalho.

Bloqueios financeiros/regra ausente e tenant suspenso mantêm PENDING com motivo e
nova data em 60 segundos. Falha de auditoria/banco reverte a tentativa e conserva
o trabalho anterior. Não há reset de orçamento externo ou substituição de cobrança.
O agendamento operacional precisa incluir o novo tipo, conforme o runbook.

A chave idempotente da transição deriva do acordo, versão esperada e alvo; a prova
financeira permanece a alocação persistida. Isso permite reutilizar uma evidência
válida numa avaliação posterior sem conflitar com a chave de uma transição anterior.

Migration aditiva 0016: escopo tenant/acordo protegido, identidade imutável e
reversão recusada se descartaria trabalho. O backfill enfileira acordos antigos não
terminais cujas obrigações já estejam integralmente alocadas; não altera Agreement,
cronograma, fatos, saldo ou hold por SQL. O worker ainda precisa validar tudo.

O teste populado encontrou e reproduziu uma falha de migration: checks de FK
diferidos ainda estavam pendentes quando o Django criava índices. A migration agora
conclui essas verificações antes dos índices, preservando a FK diferida em runtime.
O upgrade populado passou após a correção.

## Regressões específicas

Dez casos PostgreSQL: encerramento PENDING/EXPIRED/CANCELLED após último pagamento;
reexecução; falha de auditoria depois da transição/hold com rollback integral;
pendência ainda aberta; tenant suspenso; estorno impeditivo; evidência reutilizada
em transição posterior; troca de escopo recusada no SQL; upgrade populado 0015→0016
com acordo já pago e sem trabalho. Todos passaram na execução focada em 27,79 s.

## Validação consolidada

Código funcional no commit `56b549e`; teste intermitente no commit `90d0f97`.
Os hashes dos 660 arquivos foram conferidos novamente após os commits, sem mudanças.

| Verificação | Resultado |
| --- | --- |
| Suíte integral | **3.742 aprovados em 1.761,014 s, zero falhas, erros, skips ou avisos; exit code 0.** |
| Unitários na imagem final | 1.752 aprovados em 20,42 s. |
| Pagamentos, integração + unitários | 272 aprovados em 251,03 s, incluindo os dez casos novos. |
| Opt-in, benchmarks/races/migrações | 12 aprovados em 49,36 s. |
| Ruff lint / format | Aprovados. |
| mypy src | Aprovado, 480 arquivos fonte. |
| pre-commit --all-files / hooks dos commits | Aprovados, sem bypass. |
| Django check / makemigrations --check --dry-run | Sem problemas ou alterações de schema não geradas. |
| OpenAPI --validate --fail-on-warn | Aprovado. |
| Build/migrations de produção | Imagem local, banco novo até 0016, reaplicação sem pendências. |
| Smoke de produção | live/ready 200, UID 10001, tests ausentes, gateway e política indisponíveis por padrão. |

São 14 casos novos em relação aos 3.728 anteriores: dez de integração financeira e
quatro de UUID/privacidade. Os grupos de unitários e pagamentos são subconjuntos da
suíte integral, não somados como casos independentes. As execuções finais menores
também terminaram sem falhas, erros, skips ou avisos. Os 660 hashes foram conferidos
após a execução integral, sem alteração de código/testes.

| Cobertura | Base `0765333` | Atual `56b549e` | Variação |
| --- | ---: | ---: | ---: |
| Linhas global | 10.573/10.843 — 97,5099% | 10.638/10.908 — 97,5248% | +0,0148 pp |
| Branches global | 2.108/2.288 — 92,1329% | 2.120/2.300 — 92,1739% | +0,0410 pp |
| Combinada global | 96,5730% | 96,5930% | +0,0200 pp |
| Payments linhas | 98,4467% | 98,5180% | +0,0713 pp |
| Payments branches | 92,5000% | 92,8082% | +0,3082 pp |
| Payments combinada | 97,4265% | 97,5424% | +0,1160 pp |
| Agreements linhas / branches | 100% / 100% | 100% / 100% | Preservados |
| Negotiation linhas / branches / combinada | 96,5498% / 88,5057% / 94,7391% | 96,5498% / 88,5057% / 94,7391% | Preservados |

O novo módulo `consolidation.py` tem 56/56 linhas e 10/10 branches cobertos. Payments
mantém 21 branches sem execução em outras fronteiras, conforme limitação já descrita
na primeira rodada. Não houve exclusão nova de cobertura, redução de threshold,
remoção de asserts/testes ou skips. Migrations seguem fora da métrica de linhas
pela configuração original; upgrade populado e efeitos SQL foram exercitados no
PostgreSQL real. As métricas são da suíte integral, sem mistura de runs parciais.

Artefatos locais separados em `.git/neg8/second-review/`: full-suite.log,
final-tests.xml, final-coverage.json, final.coverage, summary.json,
tested-source.json, unit-final.xml/log, payments.xml/log, optin.xml/log,
targeted.xml/log, migrations.log, schema.yml, build.log e production-build.log.
Smoke HTTP em `.git/neg8/docker-second-ready.json`.
Execução inicial tentou conectar enquanto o PostgreSQL ainda estava recuperando
seus arquivos; esses erros de infraestrutura não contam como aprovação. A validação
final usa PostgreSQL 17 novo e dedicado, Redis 7.4, Python 3.11.1 e lock inalterado.
O runner integral conferiu SHA-256 de 660 arquivos de código/testes antes de iniciar.

## Custo local observado

| Cenário | Queries revisão anterior / atual | Mediana pipeline/pagamento (ms) | Mediana / máximo lock→commit (ms) |
| --- | ---: | ---: | ---: |
| CASH | 160 / 170 | 388,401 | 40,768 / 146,421 |
| 12 parcelas | 1.557 / 1.644 | 308,197 | 36,279 / 163,873 |
| 24 parcelas | 3.081 / 3.252 | 320,925 | 44,254 / 416,212 |
| Entrada + 12 | 1.684 / 1.778 | 365,328 | 48,429 / 267,985 |

O aumento de aproximadamente 5,5% a 6,3% nas queries inclui persistência/retomada do
trabalho, revalidação e auditoria. São amostras sintéticas locais sob concorrência
com outras validações, sem comparação controlada de latência, SLA ou carga real.
Nenhuma consulta materializa o histórico financeiro completo em Python; alocações
permanecem limitadas pelas no máximo 25 obrigações do acordo.

Gateway real, callback, carência e baixa financeira permanecem bloqueados até
contratos/homologação. Não houve push, PR, CI, merge ou alteração do Jira.

## Commits locais

- `90d0f97` — teste de repr sem colisão de UUID e quatro regressões explícitas.
- `56b549e` — consolidação durável, migration 0016, recuperação e dez regressões.
- Commit documental separado — relatório, runbook, ADR e referência nos cards.

O worker `consolidations` deve ser incluído no agendamento operacional; não foi
criado um scheduler de plataforma nem habilitada integração financeira real.
