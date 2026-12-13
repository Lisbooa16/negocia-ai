# NEG-40 — Ofertas iniciais

Geração INITIAL compõe exclusivamente DiscountCalculator.initial, PaymentCalculator,
PaymentScheduler e PricingValidator. Até duas alternativas CASH/INSTALLMENTS,
desconto inicial comum, maior quantidade parcelada viável e entrada mínima.
Sem juros, taxas ou recálculo financeiro paralelo. Nenhuma opção viável é resultado
controlado; não há revisão parcial.

Revisões/opções append-only, projeção corrente separada, versão sequencial por
sessão. TTL mínimo entre política, próxima publicação conhecida e sessão. Replay
reautentica consumidor e devolve revisão original com status atual; não renova TTL.
Uma INITIAL válida corrente é reutilizada. Substituição de COUNTER exige comando
explícito futuro. POST offers/initial/ e GET offers/current/ sob sessão do consumidor,
CSRF, quota herdada, allowlist, no-store e OpenAPI tipado.

Snapshot JSON com schema fechado v1, registro explícito de tipos e campos exatos:
não aceita tipos arbitrários, importação dinâmica, pickle ou payload livre. Preserva
resolução original completa, política/termos/critérios, DTO financeiro e calendário;
hidratação reconstrói tipos e executa PricingValidator. Colunas Decimal(22,6) exatas
e ajustes, Decimal(18,2) pagável, comparadas ao snapshot na leitura. Até 16 inteiros
mais seis decimais cobre saldo máximo e percentuais contratuais; ajuste assinado
é pagável menos exato. API usa strings. Não expõe termos privados do snapshot.

Migrations negotiation 0005/0006 e audit 0018. FKs compostas ligam revision/session,
policy/version, saldo, previous/current revision e option; unique de revisão por
sessão e modalidade por revisão; checks financeiros, triggers imutáveis. Idempotência
persiste referência da revisão no INSERT, sem editar comando append-only.

Validação inicial: cinco unitários novos aprovados (0,69 s) e integração de geração,
leitura e replay por credencial renovada aprovada (13,49 s). Round-trip de 1.25998,
pagável 1.26, ajuste +0.00002 comprovado. Mypy 381 arquivos sem erros. Aviso de
teardown Windows ao remover banco, nenhum teste da integração falhou.

Regressão policy encontrou três pontos de injeção de testes anteriores removidos
na extração (scope, validate_histories, limite operacional). Preservados por callbacks
no mesmo núcleo, sem duplicar seleção. Reexecução direcionada em andamento.
Execução Linux anterior montava árvore em mutação e teve erro de flush por modelos
novos; não conta como validação final. Próximas suítes usarão snapshot estável.

Aceite integral pendente: matriz concorrente, upgrade populado/reverse/reapply,
query count, branch coverage, regressão completa e CI no SHA final. Gate de acordos
continua fechado por padrão; nenhuma oferta pública é habilitada.
