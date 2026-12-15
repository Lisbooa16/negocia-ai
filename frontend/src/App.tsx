import { lazy, Suspense } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { Boundary } from "./shared/boundary";
import "./index.css";
const Consumer = lazy(() => import("./features/consumer/Consumer"));
const Backoffice = lazy(() => import("./features/backoffice/Backoffice"));
export default function App() {
  return (
    <BrowserRouter>
      <a className="skip" href="#main">
        Ir ao conteúdo
      </a>
      <Suspense fallback={<p role="status">Carregando…</p>}>
        <Routes>
          <Route
            path="/"
            element={
              <main id="main" tabIndex={-1} className="welcome">
                <span className="eyebrow">NEGOCIA AI</span>
                <h1>
                  Um novo caminho
                  <br />
                  para seus acordos.
                </h1>
                <p>Clareza para negociar. Controle para acompanhar.</p>
                <div className="actions">
                  <Link className="button" to="/consumer">
                    Portal do consumidor
                  </Link>
                  <Link className="button secondary" to="/backoffice">
                    Acesso à equipe
                  </Link>
                </div>
                <p className="muted">
                  Informações protegidas. Decisões transparentes.
                </p>
              </main>
            }
          />
          <Route
            path="/consumer/*"
            element={
              <Boundary area="consumer">
                <Consumer />
              </Boundary>
            }
          />
          <Route
            path="/backoffice/*"
            element={
              <Boundary area="staff">
                <Backoffice />
              </Boundary>
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
