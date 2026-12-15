# NEG-55 — Negociação, acordo e pagamentos (release 1.0)

Rotas: `/consumer/negotiations/:sessionId`, `/consumer/agreements`,
`/consumer/agreements/:agreementId`. Aceite e comprovante não dependem de URL com
credencial; toda leitura é reautorizada pelo backend.

Consulta/início de sessão ocorre por ação explícita com chave UUID. Sessão
existente é retomada pelo domínio; a consulta de oferta sem revisão existente
mostra ação de geração inicial. INITIAL/COUNTER/REFRESH usam contratos NEG-6,
versões esperadas e idempotência da intenção em memória. Duplo envio é bloqueado
na interface. Não há mutations disparadas por efeito React.

Ofertas exibem CASH/INSTALLMENTS, desconto, exato, pagável, ajuste, entrada e cada
parcela real. O orçamento usa RHF/Zod e strings decimais; nenhum valor comercial é
calculado em JS. Validade e estado CURRENT vêm do servidor. O calendário do
navegador pode ocultar código vencido, mas não autoriza proposta ou pagamento.

Revisão consulta a representação NEG-7, inclui texto fiel e cronograma; consentimento
inicialmente desmarcado é vinculado ao hash. Mudança de revisão/opção/versão remonta
o componente; mudança do hash invalida o checkbox. O payload contém exclusivamente
os seis campos do contrato de aceite, além da Idempotency-Key no header.
Uma chave estável é mantida por hash/intenção; timeout não cria intenção nova.
Após erro, a consulta por session_id recupera acordo já formalizado.

Novas leituras necessárias:

| Método/caminho | Finalidade | Proteções |
| --- | --- | --- |
| GET consumer/agreements/ | Página histórica e recuperação por session_id | Cadeia NEG-25 reautenticada sob locks, tenant/customer, parâmetros estritos, ordenação estável, até 100, auditoria obrigatória, no-store |
| GET consumer/agreements/{id}/charges/current/ | Retomar cobrança bloqueante após reload | Mesmo proprietário, referências mínimas sem código, no máximo 25 obrigações, quota e auditoria |

Comprovante renderiza os termos imutáveis persistidos e pode ser impresso.
Estado de acordo e estado operacional das obrigações são separados do cronograma.
Acordo criado não é quitação; SETTLED não é baixa da dívida.

Pix usa NEG-51 com valor/conta definidos no backend e chave estável em memória.
Antes de criar, a página recupera cobranças bloqueantes. UNKNOWN/CREATING impedem
substituição e ocultam código; PENDING exige resposta utilizável e validade vigente.
Não se renderiza QR arbitrário de gateway. Polling de uma cobrança é limitado a
20 respostas/15s e cancela em logout, saída, falha ou estado terminal. A cópia é
explícita e não confirma pagamento.

**Homologação pendente:** identidade pública e gateway Pix real. Não existe fake
selecionável na aplicação. Os scripts E2E instalam gateway/autoridade somente em
processo de teste ligado a PostgreSQL/Redis dedicados. A UI pública mantém os gates.

Testes novos verificam ownership de acordos, retomada de UNKNOWN, rejeição de
filtros, consentimento e conflito, parcelas desiguais, exato subcentavo, descarte
de resposta tardia e jornada real de formalização/comprovante. A regressão NEG-7/8
mantém os testes de 12/24 parcelas, idempotência, locks e integridade PostgreSQL.
