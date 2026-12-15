# NEG-9 — Relatório técnico de entrega local

Data: 15/12/2026. Branch: `feature/NEG-9-consumer-portal-backoffice`.
Entrega dos módulos NEG-54 a NEG-57 integrada ao backend existente. Não houve
push, PR, merge, consulta de CI ou escrita no Jira. Acesso público consumidor e
Pix real continuam bloqueados pelas dependências operacionais existentes.

## Matriz de aceite

| Card | Resultado implementado | Evidência reproduzível | Limite operacional |
| --- | --- | --- | --- |
| NEG-54 | Portal responsivo, sessão persistida validada antes de dados, dívidas paginadas/detalhe, estados de falha e logout | `Consumer.tsx`, testes RTL e Playwright público/autenticado | Identificação/desafio/OTP dependem de identidade e delivery homologados; não há formulário ou provedor simulado em produção |
| NEG-55 | Iniciar/retomar negociação, ofertas INITIAL/COUNTER/REFRESH, termos canônicos, consentimento explícito por hash, aceite idempotente, histórico/comprovante imutável, cobranças reais | `Negotiation.tsx`, `Agreement.tsx`, jornadas de perda da resposta, expiração, UNKNOWN e entrada + 24 parcelas | Pix externo exige provedor real homologado; QR não confiável não é renderizado |
| NEG-56 | Login staff, contexto de memberships/permissões, seleção de tenant, carteiras, dívidas, importação CSV, rascunhos e publicação de versões de política | `features/backoffice`, jornada de gestão com comandos reais | Sem CRUD genérico de estados financeiros, exclusão de fatos ou edição de política publicada |
| NEG-57 | Dashboard autorizado, filtros, séries e tabelas exatas; acordado/recebido/conciliado separados, estados atuais, divergências, holds e correlação pendente | `modules/reporting`, testes de coortes/deduplicação/moedas/isolamento/falhas, benchmark | Líquido, reversões monetárias e taxas sem evidência/coorte aprovada aparecem indisponíveis |

As entregas individuais detalham o aceite: [NEG-54](NEG-54-entrega.md),
[NEG-55](NEG-55-entrega.md), [NEG-56](NEG-56-entrega.md) e
[NEG-57](NEG-57-entrega.md). Definições financeiras estão no
[catálogo de métricas](NEG-57-metricas-v1.md).

## Arquitetura e integridade

React com TypeScript strict, Vite, Tailwind, componentes compartilhados com Radix,
TanStack Query, React Hook Form/Zod, React Router e Recharts. Dependências exatas
e lockfile versionados. Áreas e dashboard carregados sob demanda. Cliente REST
tipado valida respostas; projeções críticas são verificadas contra OpenAPI gerado.
Decisões na [ADR-028](adr/ADR-028-react-consumer-and-backoffice.md).

Cookies e CSRF permanecem no backend. Cache em memória é separado por área,
identidade, tenant e época; troca de contexto aborta requests e destrói o cache.
Logout oculta os dados imediatamente; falha de logout mantém tela oculta e permite
repetir a saída. Nenhum token, CPF ou dado financeiro vai para localStorage ou
sessionStorage. Não há analytics, service worker ou segredo no bundle.

Valores monetários trafegam como strings; cálculo comercial permanece em Decimal
no Django. Coordenadas numéricas do gráfico têm limite explícito e não alimentam
regras financeiras. Tabelas e tooltips mantêm os valores exatos do servidor.
Consentimento começa desmarcado e é reiniciado quando mudam os termos. Chaves de
intenção permanecem estáveis durante tentativas; acordos são recuperados após
resposta perdida. Cobrança UNKNOWN é consultada após reload e não oferece novo
Pix arbitrário. O comprovante canônico não muda com o estado operacional.

O backend adiciona contexto de permissões, consulta de sessão consumer, histórico
de acordos, referências de cobranças correntes e relatório agregado. Todos
reautenticam e autorizam o escopo. Não altera contratos financeiros NEG-8. A única
migration é aditiva do catálogo de auditoria. Dashboard exige `dashboard:read`
(MANAGER), quota Redis, snapshot PostgreSQL REPEATABLE READ e auditoria obrigatória;
falhas retornam erro fechado. Consultas independentes impedem multiplicação por
joins e não deduplicam pagamentos pelo valor.

CSP impede scripts inline/eval e estilos em elementos style inline; atributos de
estilo são permitidos para gráficos/Radix. O diálogo usa overlay próprio sem
injeção de stylesheet, mantendo foco preso e restauração. Proxy serve API sem
cache e não transforma API 404 em SPA. Compose oferece build Node e runtime Nginx
sem root; produção requer ingresso TLS e configuração Django production.

## Verificação backend

Baseline PostgreSQL/Redis: **3.742 testes passaram**, em 2.451,74 s.
Regressão completa: **3.752 passaram**, em 2.795,75 s. Suplemento final:
**38 passaram**, em 108,16 s, dos quais 23 já estavam na execução completa.
União: **3.767 testes distintos**, sem falhas ou skips nessas execuções;
25 casos adicionais ao baseline. O suplemento cobre alterações posteriores à
coleta da execução completa. Não se afirma uma execução única de 3.767 casos.

Cobertura final observada: **97,5819% linhas**, **92,2650% branches**,
**96,6635% combinado**. Reporting e agreements: 100% linhas/branches;
payments: 98,4796% linhas e 92,5676% branches. Não se declara 100% global.

O pytest-cov não preservou o segundo arquivo SQLite solicitado neste ambiente.
`tests/merge_neg9_coverage.py` une os conjuntos observados dos JSON originais,
valida mapas de statements/branches contra a fonte final e utiliza somente o
suplemento para reporting alterado. Não inventa observações nem exclui linhas para
melhorar percentuais. Resultado em
[backend-verification.json](evidence/NEG-9/backend-verification.json).

A coleta da suíte baseline precedeu a implementação, mas a descoberta de fontes
da cobertura incluiu arquivos criados durante sua execução. Seus percentuais brutos
(95,3430% linhas; 90,4803% branches; 94,5029% combinado) **não representam snapshot
isolado da fonte antiga**. A referência histórica informada no prompt não foi
substituída por essa medição nem usada para fabricar comparação equivalente.
Qualificação em [baseline](evidence/NEG-9/backend-baseline-summary.json).

Ruff, mypy (489 fontes), Django check, migrations sem pendências e geração OpenAPI
com validação/fail-on-warn passaram. Testes verificam pagamentos distintos de mesmo
valor, webhook repetido, moeda, timestamp de recebimento diferente de alocação,
RBAC, tenant/consumer alheio, Redis indisponível/malformado, auditoria obrigatória,
query repetida e correlação pendente sem atribuição falsa.

## Frontend, navegador e operação

Typecheck de fontes e testes, ESLint e build passaram. **52 testes em 7 arquivos**
passaram. Cobertura Vitest global: 47,33% linhas e 45,43% branches; a camada shared
atingiu 93,96% linhas. Dinheiro, datas e expiração têm guardas específicas de
cobertura; dinheiro cobre 100% de branches. Essa cobertura global é uma limitação
real: os testes Playwright complementam jornadas, mas não entram no percentual
Vitest e não justificam afirmar cobertura integral de todas as telas.

Playwright autenticado: **16 passaram em 3,4 minutos**, desktop e 320 px, com
backend real PostgreSQL/Redis e autoridades/gateway exclusivamente sintéticos.
Verificou ausência de violações CSP e erros JavaScript, consentimento, contraproposta,
recebimento sintético pelo inbox real, comprovante após quitação, UNKNOWN após reload,
isolamento, resposta perdida, expiração e entrada com 24 parcelas residuais desiguais.
Playwright público: **15 passaram**, em cinco viewports (320/375/768/1024/1280),
com API do compose e gate real fechado. Há verificações axe/teclado/layout nas
jornadas. Screenshots versionadas ficam em `docs/evidence/NEG-9`.

Build Docker de API/frontend concluído; compose saudável em localhost:8080.
UIDs runtime: API 10001, frontend 101. O [smoke](evidence/NEG-9/docker-smoke.json)
confirmou SPA/deep links/assets, API 404 preservado, consumer 503, staff 403,
CSRF, health 200 e limite consumer 413. Interrupções controladas de Redis e
PostgreSQL produziram readiness 503, restaurando 200 após retorno de cada serviço.
Os serviços foram restaurados. Logs PowerShell incluem avisos NativeCommandError
ao redirecionar stderr; os resultados foram conferidos pelos testes, imagens
geradas, status e códigos HTTP, sem usar esses avisos como prova de falha/sucesso.

O [benchmark](evidence/NEG-9/benchmark.json) mediu 1/100/1.000 dívidas sintéticas,
três amostras por tamanho, **sem histórico de acordos/pagamentos**. Foram 24
queries por requisição, medianas 96,863/107,021/108,831 ms. Não comprova escala do
histórico financeiro, concorrência, p95 ou SLA. Relatórios limitam período a 366
dias, quota a 30/minuto por ator/tenant e statement timeout a 5 segundos.

## Pendências explícitas

Homologação de identidade/delivery e Pix real; ingresso TLS, segredos e operação
production; validação visual final; testes de carga com histórico financeiro e
concorrência; auditoria de acessibilidade com tecnologia assistiva. As verificações
axe, teclado, contraste/foco e responsividade automatizadas não são certificação.
O browser não dispõe de comandos de liberação de hold, baixa, estorno ou mudança
arbitrária de estado. NEG-10/IA/omnichannel permanece fora do escopo.

Execução, isolamento dos testes sintéticos, produção e rollback estão no
[runbook](NEG-9-runbook.md). Não habilitar gates para demonstrar a interface.

## Commits locais de implementação

- `0120b009d90ee81f4bade47ae86a0c1ad6658101` — APIs de portal e reporting.
- `a6274d31a6eeecd5f38dfae62a702c58c1486ffa` — fatos sem correlação e validação de quota.
- `f3e8ec4cc36098fb1e0586fb21c6c4b830c25706` — frontend, proxy, testes finais e validação de queries repetidas.

A documentação/evidências são fechadas em commit local posterior. Hooks normais
permanecem habilitados. Nenhum artefato de grant/cookie, trace ou segredo operacional
é versionado; imagens e dados de demonstração são sintéticos.
