# ADR-024 — Composição e revalidação do Pricing Engine

Status: aceito. NEG-37.

PricingValidator.validate(resolution, discount, plan, schedule) recebe a resolução
original. Valida estrutura, compara a proveniência completa de todos os estágios,
recalcula desconto com DiscountCalculator, plano com PaymentCalculator e calendário
com PaymentScheduler. Não duplica fórmulas. Compara igualdade integral, inclusive
ordem dos centavos, tipo/índice/data/valor dos pagamentos e termos da versão.

Precedência: estrutura/proveniência → desconto/líquido → pagamentos → calendário.
Tipos e snapshots corrompidos geram exceção sanitizada; divergências de condições
válidas retornam PricingRejection, preservando razões DiscountLimits/PaymentLimits.
Rejeição tem somente motivo. FinancialAcceptance é imutável e oculta condições
no repr; não é credencial e não pode ser confiado sem nova validação.

NEG-39 avaliará elegibilidade; NEG-40 comporá oferta inicial; NEG-41 tratará
contraproposta; NEG-43 versionará e validará ofertas/expiração; NEG-46 formalizará.
Esses consumidores deverão revalidar autorização, identidade, saldo, política e
versões sob locks Tenant-first na transação de persistência, incluindo snapshots
e auditoria obrigatória tipada. Nada é persistido ou autorizado nesta sprint.
Não se gera expires_at; offer_expiry_hours é distinto do prazo de primeiro pagamento.

A timezone fixa é carregada na inicialização do módulo. As chamadas de cálculo
usam o objeto já carregado, sem acesso a dados externos de timezone.
