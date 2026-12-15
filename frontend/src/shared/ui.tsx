import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useState } from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva } from "class-variance-authority";
import { clsx } from "clsx";
import { twMerge } from "tailwind-merge";
import { ApiError } from "./api";
const variants = cva(
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-transparent px-4 py-2.5 font-semibold cursor-pointer disabled:cursor-not-allowed disabled:opacity-60",
  {
    variants: {
      variant: {
        default: "bg-primary text-white hover:bg-blue-800",
        secondary: "border-slate-300 bg-surface text-ink hover:bg-slate-100",
      },
    },
    defaultVariants: { variant: "default" },
  },
);
// shadcn/ui composition: Radix Slot and CVA; component source belongs to this app.
export function Button({
  asChild,
  variant,
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  asChild?: boolean;
  variant?: "default" | "secondary";
}) {
  const Component = asChild ? Slot : "button";
  return (
    <Component
      className={twMerge(clsx(variants({ variant }), className))}
      data-slot="button"
      {...props}
    />
  );
}
export function Card({ children }: { children: ReactNode }) {
  return <section className="card">{children}</section>;
}
export function Failure({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  const [offset, setOffset] = useState(0);
  const issues = error instanceof ApiError ? error.issues : [];
  return (
    <div role="alert" className="alert">
      <strong>
        {error instanceof ApiError
          ? error.message
          : "Não foi possível carregar as informações."}
      </strong>
      {error instanceof ApiError && error.correlationId && (
        <p>Referência: {error.correlationId}</p>
      )}
      {!!issues.length && (
        <>
          <div className="table-wrap">
            <table>
              <caption>Erros de validação do arquivo</caption>
              <thead>
                <tr>
                  <th>Linha</th>
                  <th>Campo</th>
                  <th>Código</th>
                </tr>
              </thead>
              <tbody>
                {issues.slice(offset, offset + 20).map((issue, index) => (
                  <tr key={index}>
                    <td>{issue.line}</td>
                    <td>{issue.field}</td>
                    <td>{issue.code}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager offset={offset} count={issues.length} onChange={setOffset} />
          <p>
            Relatório limitado aos erros retornados pelo servidor; o arquivo não
            foi importado.
          </p>
        </>
      )}
      {retry && (
        <Button variant="secondary" onClick={retry}>
          Tentar novamente
        </Button>
      )}
    </div>
  );
}
export function Loading() {
  return (
    <div role="status" className="skeleton">
      Consultando informações…
    </div>
  );
}
export function LogoutState({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}) {
  return error ? (
    <Card>
      <h1>Dados ocultados</h1>
      <p>
        Não foi possível confirmar o encerramento da sessão no servidor. Tente
        novamente para concluir a saída.
      </p>
      <Failure error={error} retry={retry} />
    </Card>
  ) : (
    <Loading />
  );
}
export function Empty() {
  return (
    <Card>
      <h2>Nenhum registro encontrado</h2>
      <p>Não há informações para os filtros selecionados.</p>
    </Card>
  );
}
export function Pager({
  offset,
  count,
  onChange,
}: {
  offset: number;
  count: number;
  onChange: (offset: number) => void;
}) {
  return (
    <nav aria-label="Paginação" className="actions">
      <Button
        variant="secondary"
        disabled={!offset}
        onClick={() => onChange(Math.max(0, offset - 20))}
      >
        Anterior
      </Button>
      <span>
        {count} registros · página {Math.floor(offset / 20) + 1}
      </span>
      <Button
        variant="secondary"
        disabled={offset + 20 >= count}
        onClick={() => onChange(offset + 20)}
      >
        Próxima
      </Button>
    </nav>
  );
}
