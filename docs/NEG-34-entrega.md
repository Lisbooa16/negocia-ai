# NEG-34 — Discount Calculator

Serviço puro em modules.negotiation.domain.discount_calculator. Métodos initial
(inicial da versão) e requested (percentual explícito) reutilizam DiscountLimits.
DiscountCalculation preserva FinancialProvenance com a resolução completa isolada,
Money base/abatimento/líquido e percentual nominal. PricingRejection só contém motivo.
Erros estruturais propagam InvalidPolicyError/InvalidPricingError, sem saldo parcial.

Fórmula em inteiros: divmod(saldo_centavos * (10000 - pontos_base), 10000),
somando um centavo quando resto >= 5000. Abatimento = saldo - líquido.
A quantização pode produzir diferença de até meio centavo em relação ao percentual
nominal; percentual efetivo não é nova autorização. Líquido zero é rejeitado.
Snapshot inclui termos, IDs completos, versão do saldo, as_of e business_date;
data comercial é conferida em America/Sao_Paulo, sem relógio ou I/O.

Validação: 1243 testes unitários aprovados (25 novos nesta etapa); Mypy sem erros
em 346 arquivos; Ruff check/format e git diff --check aprovados.
Sem endpoints, migrations, persistência ou nova autorização.

Revisão P2: consumidor revalida estrutura de DiscountCalculation antes de acessar
proveniência. Adulteração de líquido/abatimento com soma preservada é rejeitada.
