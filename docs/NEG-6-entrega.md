# NEG-6 — Negotiation Engine

## Diagnóstico e plano incremental

Base limpa em `develop`, fetch confirmado em 11/12/2026:
`efdb237887fe60b2c3fb471eae39aa244b9d2917`. PR #24 integrado; NEG-33..37
em Feito no Jira. NEG-6 e NEG-38..44 lidos integralmente, incluindo DoD.
Branch `feature/NEG-6-negotiation-engine`. Nenhum merge automático.

Baseline medido: uv sync --locked aprovado; 1419 unitários aprovados em 11,66 s;
Ruff lint/format aprovados (524 arquivos); Mypy 350 arquivos sem erros.
Suíte completa PostgreSQL 17 / Redis 7.4 iniciada em banco dedicado; resultado
ainda pendente. Uma segunda execução usa worktree imutável no SHA base em Linux.
Resultados históricos não são apresentados como novas medições.

Ordem: NEG-38 sessão/eventos/idempotência → NEG-39 elegibilidade/gate de acordos
→ NEG-40 revisões/opções → NEG-41 busca por orçamento → NEG-42 matriz
→ NEG-43 validade/refresh → NEG-44 histórico. Validar e commitar cada incremento.

## Segurança e limites

NEG-25 mantém acesso público desabilitado. Gate de acordos deverá permanecer
fechado até NEG-46. Sem aceite, acordo, pagamento, frontend, IA ou canais externos.
NEG-45/46 repetirão revalidações na própria transação; NEG-47, NEG-54/55 e
NEG-58/59/60 ficam como integrações futuras. Nenhuma declaração de conformidade LGPD.

Status do épico: implementação em andamento; gates e aceite final pendentes.

## Incrementos implementados

| Card | Commit | Evidência incremental |
| --- | --- | --- |
| NEG-38 | 87cb683 | 21 testes novos aprovados |
| NEG-39 | 3928d65 | 211 testes de negociação aprovados |
| NEG-40 | dc4022e | 221 testes direcionados aprovados |
| NEG-41 | 7981e35 | Exemplo 52%/12×200 e referência exaustiva pequena |
| NEG-42 | 3d46677 | 36 transições adicionais e 66 testes aprovados |
| NEG-43 | 5bc66d7 | 67 testes de integração/estados aprovados |
| NEG-44 | 224f781 | 269 testes de negociação e fluxo e2e separado aprovado |

Todos possuem código, migration quando necessária, testes e relatório próprios.
Os resultados são de subconjuntos, não devem ser somados como testes distintos.
Nenhum card foi movido para Feito; nenhum merge executado.

## Baseline completo confirmado

Worktree Linux imutável do SHA base: 2975 aprovados em 1434,62 s, sem avisos.
Linhas: 7177/7364 (97,4606%). Branches: 1417/1516 (93,4697%). Cobertura combinada
96,7793% (97% exibido). A execução Windows também passou nos 2975, em 1409,80 s,
com aviso de timeout somente ao remover o banco. A cobertura Windows não é usada
porque a análise final de fontes ocorreu durante evolução da árvore principal.

## Revisão própria e verificação complementar

Corrigidos replay INITIAL sem opção viável que não auditava releitura, e checagem
de consistência entre snapshot e metadados de revisão. Comparação de vigência
também considera termos originais completos, vencimento e saldo. Chave de HMAC
de contraproposta não pode reutilizar chaves de segurança existentes.

Dez corridas passaram em 20,61 s com conexões distintas e espera Lock comprovada
em pg_stat_activity: counter/close e counter/revogação de grant, verificação,
suspensão e disable de política, ambas ordens de commit. Três testes adicionais
passaram em 15,56 s: quota Redis real, conexão Redis indisponível e duas rodadas de
upgrade/reverse/reapply com sessão populada. Quatro testes SQL de imutabilidade e
escopo composto passaram em 17,91 s. Dezessete testes de snapshots adversos e
replay sem opção passaram em 11,69 s. Esses tempos não constituem SLA.

Ruff/pre-commit, Mypy (395 arquivos), Django check, migrations check e OpenAPI
--validate --fail-on-warn passaram no estado testado. Suíte integral Linux do
snapshot 224f781 em execução; não valida ainda as correções posteriores. Cobertura
final, smoke Docker e três jobs CI do SHA revisado seguem pendentes.

Não se declara aceite integral enquanto faltar evidência obrigatória. Além dos
gates finais, ainda faltam cenários adicionais de concorrência de saldo/publicação,
expiração e isolamento simultâneo entre tenants, e cobertura suficiente de todas
as fronteiras novas. Acesso público bloqueado; gate real de acordos depende NEG-46.

## Complemento de revisão

PR em rascunho: https://github.com/Lisbooa16/negocia-ai/pull/25, destino develop.
SHA 7ef34f2: Fast quality checks e Docker Smoke Test remotos aprovados no run
48882546474; Backend Validation em execução na observação. Isso não valida o
complemento posterior abaixo.

Adicionada constraint `neg_session_runtime_status`: nem INSERT SQL/ORM alcança
OFFER_ACCEPTED/AGREEMENT_CREATED/COMPLETED. Migration aditiva 0012; sete testes de
integridade/estados reservados aprovados em 13,98 s. Catálogo canônico de estados
permanece no domínio para evolução futura, sem caminho operacional atual.

Ampliada concorrência para writers reais de saldo/publicação e independência entre
tenants. Dezesseis corridas passaram em 28,48 s; duas corridas geração/expiração
adicionais passaram em 12,97 s. Em ambos houve aviso de teardown Windows ao remover
banco, sem falha de teste. Cenários usam pg_stat_activity/conexões independentes,
não sleep isolado. Mensagens comerciais agora incluem motivos controlados de
encerramento, expiração e inviabilidade.

Smoke local dedicado: build, containers saudáveis, migrations aplicadas duas vezes,
inicialização CPF duas vezes, UID 10001 e readiness 200. Indisponibilidade real será
testada somente nos containers dedicados. Mypy 396 arquivos sem erros; unitários
1492 aprovados em 29,16 s, sem serviços. Coleta atual: 3103 testes (128 adicionais
ao baseline), sendo 1492 unitários e 1611 integrações. Coleta não é execução.

Os cenários concorrentes citados como pendentes no registro anterior foram
acrescentados. Permanecem pendentes cobertura final, matriz de todos os ramos
novos e validação integral no SHA final. Nenhum merge ou alteração Jira.

## Correções da revisão da PR #25 — 13/12/2026

Implementados cálculo COUNTER fora dos locks com revalidação transacional,
validade efetiva única de ofertas e versionamento HMAC com replay legado.
Execução local atual: 3.213 testes aprovados; referência real `71c8cbb` reexecutada
com 3.166 aprovados. Linhas 97,0918% → 97,1562%; branches 91,0284% → 91,2973%,
sem regressão. Os percentuais antigos acima são históricos, de outra base.
Smoke Docker, controles de qualidade e cenários concorrentes locais aprovados.
Retenção mediana total dos locks no benchmark: 0,735586 → 0,174914 s (−76,22%).
Resultados, comandos, limites, comparação dos critérios Jira e procedimento de
rotação estão no [relatório complementar](NEG-6-revisao-PR25.md).
CI não consultado por instrução da tarefa; gates NEG-25/NEG-46 preservados.
