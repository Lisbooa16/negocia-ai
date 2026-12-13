# NEG-42 — Máquina de estados

Matriz imutável central em domain/session.py:

| Origem | Comando e destino |
| --- | --- |
| OPEN | Elegibilidade ELIGIBLE → ELIGIBILITY_CHECKED |
| ELIGIBILITY_CHECKED | INITIAL validada → OFFER_GENERATED |
| OFFER_GENERATED | COUNTER → NEGOTIATING; refresh explícito → OFFER_GENERATED |
| NEGOTIATING | COUNTER/refresh → NEGOTIATING |
| Quatro estados operacionais | CLOSE autorizado → CLOSED; TTL atingido → EXPIRED |
| EXPIRED/CLOSED | Nenhuma reabertura |

OFFER_ACCEPTED, AGREEMENT_CREATED e COMPLETED são reservados a NEG-45/46.
Nenhum comando atual alcança esses estados. Handoff é evento, sem terminalizar.
Reavaliação não regride estado. Mutação efetiva incrementa version; seq de evento
é independente. Replay não incrementa versão nem seq. UUID não é autorização.

Migration 0008 adiciona trigger de ciclo de vida: protege identidade/TTL/canal,
relógio monotônico, sequência não decrescente, versão +1 e matriz sem aceite/acordo.
Não substitui autorização transacional. Igualdade entre eventos e projeções exige
protocolo de escrita; SQL privilegiado continua fora da garantia operacional.
Teste SQL de versão inválida agora comprova trigger mais precoce (SQLSTATE23514,
neg_session_lifecycle), em vez do CHECK anterior, que permanece no banco.

POST rejeita JSON não objeto; falhas técnicas de policy/pricing são sanitizadas
como 503. Handoff passa por caso de uso tipado e valida IDs/versão estritos.

Validação: 36 casos novos cobrem produto cartesiano origem operacional/destino.
66 testes de estados e integração aprovados em 20,20 s. Regressão de negociação
anterior: 208 unitários aprovados em 17,76 s. Mypy 386 arquivos sem erros; Ruff
aprovado. Pre-commit executado pelo commit.

Baseline completo inicial confirmado: 2975 aprovados em 1409,80 s, com aviso de
teardown ao remover banco. Cobertura confiável será extraída da execução Linux
em worktree imutável; análise Windows ocorreu durante evolução dos fontes.
Pendentes: todas as ordens concorrentes exigidas, regressão/cobertura final e CI.
