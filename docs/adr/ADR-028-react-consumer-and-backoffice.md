# ADR-028 — SPA React e fronteiras do navegador

Data: 15/12/2026. NEG-9, releases 1.0 (NEG-54/55) e 1.1 (NEG-56/57).

## Decisão

Uma SPA React/TypeScript strict em `frontend/`, construída com Vite e servida
estaticamente pelo Nginx sem privilégios. React Router separa consumidor e equipe;
dashboard e áreas possuem carregamento sob demanda. Tailwind e componentes de
composição shadcn/ui (Radix Slot/Dialog, CVA) pertencem ao repositório. Fonte do
sistema, sem CDN, analytics, service worker ou autenticação externa adicional.

Django/DRF continua sendo a autoridade para identidade, RBAC e finanças. O cliente
Fetch valida respostas críticas com Zod, envia cookies same-origin, obtém CSRF pelo
contrato existente e normaliza falhas sem apresentar payloads internos. OpenAPI é
exportado pelo Django e gera tipos com openapi-typescript. As projeções críticas
possuem verificações de compatibilidade no build em `contract-checks.ts`.

## Identidade e estado

Consumidor e equipe possuem instâncias distintas de ApiClient e QueryClient.
Cada identidade e tenant monta uma nova fronteira. O endpoint consumidor de sessão
retorna somente autenticação e um UUID opaco de escopo; esse UUID não é uma
credencial e não autoriza leitura. Login staff usa os contratos NEG-18; contexto
efetivo retorna memberships ativos e capabilities do catálogo, sem grants do cliente.

Toda requisição combina AbortSignal da geração, do TanStack Query e timeout de
20 segundos. Antes e depois de ler o JSON a geração é conferida. Logout esconde
o conteúdo imediatamente, aborta o cliente antigo e usa cliente separado para
revogar o cookie. Troca de tenant/identidade desmonta formulários e caches. Uma
negativa financeira 401/403 encerra a fronteira, cancela trabalho e remove dados.
Não há persistência de dados financeiros ou credenciais em storage do navegador.

O UUID de sessão não detecta magicamente alterações de cookie antes de consultar
o servidor: a sessão é revalidada ao focar a janela e cada operação é reautorizada
no backend. Dados já entregues não podem ser retroativamente retirados do usuário.

## Integridade financeira

Dinheiro é string no navegador; formatação preserva todas as casas decimais.
Ofertas, cronogramas e comprovantes vêm dos módulos NEG-5/6/7. Revisão canônica
contém hash/schema, sessão e opções; consentimento é inicialmente desmarcado e
vinculado ao hash. Cada intenção de aceite mantém UUID estável em memória.
Erros ambíguos consultam acordos da sessão; reload consulta o estado persistido.

Cobranças bloqueantes são recuperadas por acordo antes de habilitar criação.
CREATING/UNKNOWN não mostram código nem permitem substituição. Pix é exibido
somente em PENDING com código autorizado e validade conservadoramente vigente.
Não se renderizam SVG, HTML ou URLs de QR arbitrários. O gateway runtime continua
indisponível; um formato de QR seguro depende do contrato homologado do provedor.
Polling é de 15 segundos, até 20 respostas, interrompido em falha/estado terminal,
desmontagem ou logout. Retry-After impede novas requisições até o prazo informado.

## Recuperação financeira

`modules/reporting` é read model SQL independente. Capability explícita
`dashboard:read` é concedida somente a MANAGER; OPERATOR e superuser sem vínculo
continuam negados. Não foram criados grants genéricos para mutações financeiras.
Relatórios usam PostgreSQL REPEATABLE READ, autorização dentro do snapshot e
auditoria obrigatória antes da resposta, sem lock de escrita no tenant. Redis
limita relatórios a 30 por ator/tenant/minuto; indisponibilidade falha fechada.
Cada statement possui limite de 5 segundos; o período máximo é 366 dias.

Agregações independentes não multiplicam acordos por parcelas/webhooks. Recebimento
usa confirmed_at; alocação usa created_at. Moedas ficam separadas. Fatos não
correlacionados só aparecem no total autorizado do tenant, nunca são atribuídos
por suposição a uma carteira. Snapshot atual de estados, holds e vencimentos é
explicitamente distinto de eventos no período. Ver catálogo versionado NEG-57.

## Entrega e limites

Mesmo origin por proxy; /api e /health nunca passam pelo fallback da SPA.
API/HTML usam no-store; a configuração conservadora também não armazena assets.
CSP bloqueia scripts inline/eval, frames e conexões externas. A exceção
`style-src-attr 'unsafe-inline'` atende estilos de Recharts/Radix, sem permitir
scripts inline. TLS/HSTS pertencem ao ingresso HTTPS; não se inventa TLS no compose
de desenvolvimento. Cookies e gates existentes não foram enfraquecidos.

As autoridades de teste e o gateway sintético estão somente em `tests/`; não
existe flag runtime para selecioná-los. Homologação NEG-25, entrega de desafios,
provedor Pix real, baixa contábil e reversões automáticas permanecem fora da
entrega pública. A identidade visual é proposta inicial, não aprovação de marca.
