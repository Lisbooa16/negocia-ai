# NEG-37 — Pricing Validator

Facade pura recebe a resolução original e desconto/plano/calendário tipados.
Revalida estrutura e proveniência completa; recalcula cada estágio pelos serviços
existentes e compara todos os campos, com precedência determinística.

A revisão P1 do PR #24 adaptou a validação para precisão integral: saldo, líquido
exato, abatimento exato, total pagável, abatimento pagável, ajuste assinado, mínimo
exato e mínimo pagável são conferidos separadamente pela recomposição do plano.
As duas conversões e seus modos/ajustes integram a igualdade do DTO.

Testes alteram líquido/abatimento em 0.000001 com soma preservada, valor exato ou
pagável da conversão, ajuste positivo/negativo, modo de arredondamento, mínimo
exato/pagável/ajuste e abatimento pagável. Todos são rejeitados. Estrutura corrompida
é erro técnico sanitizado, não rejeição comercial genérica.

Calendário continua sendo recomputado a partir do plano pagável, sem novos
arredondamentos. Proveniência de tenant/dívida/credor/carteira, política/versão,
termos, balance_version, as_of e business_date permanece integralmente comparada.

Fluxo de negócio preservado: saldo R$5000 → 52% → R$2400 → zero de entrada →
12 × R$200 → calendário mensal → FinancialAcceptance, sem autorização de oferta.
Integração futura NEG-39/40/41/43/46 e revalidação transacional descritas em ADR-024.
Métricas e resultados finais: SPRINT-05-entrega.md. Sem migrations ou endpoints.
