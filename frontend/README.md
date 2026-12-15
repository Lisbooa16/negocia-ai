# Negocia AI — aplicação web

React, TypeScript strict, Vite, Tailwind e componentes compartilhados com Radix.
Portal em `/consumer`; área staff em `/backoffice`. API no mesmo origin por proxy;
não colocar credenciais em variáveis VITE_*.

```powershell
npm ci
npm run dev
npm run typecheck
npm run lint
npm run test:coverage
npm run build
npm run e2e
```

Desenvolvimento usa API localhost:8000. Docker disponibiliza localhost:8080.
Acesso público consumidor e Pix real continuam sujeitos aos gates do backend.
Não existem provedores fictícios no build de produção.

Consulte o [runbook](../docs/NEG-9-runbook.md), o
[relatório](../docs/NEG-9-entrega.md) e a
[arquitetura](../docs/adr/ADR-028-react-consumer-and-backoffice.md).
