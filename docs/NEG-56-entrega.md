# NEG-56 — Backoffice (release 1.1)

Login/logout existentes, contexto efetivo em `/api/v1/auth/context/`, seleção
somente entre memberships ativos, navegação por capabilities e breadcrumbs de
organização/área. A resposta de contexto é aditiva: `/auth/me/` não foi alterado.
Roles/capabilities são retornadas pelo catálogo do servidor. UUID/is_staff/menu
não são fronteira de autorização. Todas as APIs de negócio mantêm NEG-2/3/4.

Funcionalidades expostas:

- Carteiras: listagem paginada, filtro de estado, detalhe, criação, nome e estado
  pelos comandos existentes. Sem exclusão de histórico.
- Dívidas: listagem paginada, filtro de estado, detalhe, cadastro vinculado a
  contrato/carteira autorizados e atualização versionada de saldo OPEN com
  confirmação. Não há PATCH genérico de saldo, baixa ou alteração de acordos.
- Importações: seleção de carteira real, CSV v1, 2 MiB/1.000 linhas, upload
  multipart idempotente, resultado persistido e consulta do batch. Erros mostram
  somente linha/campo/código sanitizados; o relatório limitado retornado pelo
  backend é paginado localmente em 20 itens. Não se fabrica progresso ou job.
- Políticas: listagem, detalhe/versionamento, rascunho, nova versão baseada na
  anterior e publicação explícita por confirmação. Rascunhos são registros
  imutáveis no domínio atual: edição corresponde a registrar nova versão.

A criação de política permite os parâmetros comerciais existentes e a nova
versão preserva critérios de origem. Simulação não é apresentada porque não há
contrato HTTP aprovado de preview a ser usado. Não se reimplementa Pricing Engine.

Não há menus de baixa, estorno, edição de consentimento, liberação de hold,
provisionamento de gateway ou administração de segredos. Consultas operacionais
financeiras aparecem agregadas no dashboard autorizado; não foram concedidos
grants genéricos de detalhe staff para fatos pessoais do consumidor.

Troca de tenant/identidade cancela leituras e mutations antigas, limpa o cache e
remonta formulários. Teste RTL libera resposta atrasada de A após entrar em B e
verifica que ela não é exibida. Backend continua reautorizando cada operação;
ocultação de botões não substitui RBAC.

E2E de gestão usa login real, criação de carteira, importação sintética e criação,
publicação e nova versão de política. A matriz e os testes de concorrência,
auditoria/rollback e imutabilidade dos módulos existentes continuam na regressão.
Pendências de homologação operacional/acessibilidade constam no relatório geral.
