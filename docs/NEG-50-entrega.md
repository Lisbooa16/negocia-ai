# NEG-50 — Contratos de pagamento

Contratos frozen tipados separam criação/consulta, verificação de webhook sobre
bytes originais e consulta de transações. Money.cents exige centavos exatos, sem
arredondamento. Configuração versionada vincula tenant, credor e conta; capabilities
insuficientes falham fechado. Referências de segredo não carregam credenciais.

GatewayFailure distingue rejeição, configuração, autenticação, falha transitória,
limite, indisponibilidade, resposta inválida, ambiguidade e integridade.
UnavailablePaymentGateway é a única composição runtime. Não existe seletor por
ambiente para fake; o fake reside em tests. Nenhuma API de fornecedor é presumida.

Validação local: testes em tests/unit/payments/test_contracts.py; evidências finais
consolidadas no relatório NEG-8. Integração financeira real permanece indisponível
até seleção, documentação oficial e homologação de provedor/conta, além do NEG-25.
