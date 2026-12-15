import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiClient } from "./api";
const Context = createContext<{
  api: ApiClient;
  reset: () => void;
  epoch: string;
} | null>(null);
function createBoundary() {
  return {
    api: new ApiClient(),
    query: new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
          staleTime: 0,
          gcTime: 0,
          refetchOnWindowFocus: true,
        },
        mutations: { retry: false },
      },
    }),
    epoch: crypto.randomUUID(),
  };
}
export function Boundary({
  children,
  area,
}: {
  children: ReactNode;
  area: string;
}) {
  const [state, setState] = useState(createBoundary);
  const [denied, setDenied] = useState(false);
  state.api.onDenied = () => {
    state.api.retire();
    void state.query.cancelQueries();
    state.query.clear();
    setDenied(true);
  };
  useEffect(
    () => () => {
      state.api.retire();
      void state.query.cancelQueries();
      state.query.clear();
    },
    [state],
  );
  function reset() {
    state.api.retire();
    void state.query.cancelQueries();
    state.query.clear();
    setState(createBoundary());
    setDenied(false);
  }
  return (
    <Context.Provider
      value={{ api: state.api, reset, epoch: `${area}:${state.epoch}` }}
    >
      <QueryClientProvider client={state.query}>
        <div key={state.epoch}>
          {denied ? (
            <main id="main" tabIndex={-1}>
              <h1>Sessão não autorizada</h1>
              <p>
                O acesso foi interrompido. Verifique sua identidade e as
                permissões atuais.
              </p>
              <button className="button" onClick={reset}>
                Verificar acesso novamente
              </button>
            </main>
          ) : (
            children
          )}
        </div>
      </QueryClientProvider>
    </Context.Provider>
  );
}
export function useBoundary() {
  const value = useContext(Context);
  if (!value) throw new Error("Missing security boundary");
  return value;
}
