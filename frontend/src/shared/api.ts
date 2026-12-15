import { z } from "zod";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly correlationId: string | null;
  readonly retryAfter: number;
  readonly issues: { line: number; field: string; code: string }[];
  constructor(
    status: number,
    code: string,
    correlationId: string | null,
    retryAfter = 0,
    issues: { line: number; field: string; code: string }[] = [],
  ) {
    super(
      status === 401 || status === 403
        ? "Acesso não autorizado. Verifique sua sessão."
        : status === 429
          ? "Limite de tentativas. Aguarde antes de tentar novamente."
          : status === 409
            ? "As informações mudaram. Consulte o estado atual antes de continuar."
            : status === 404
              ? "Recurso indisponível ou não autorizado."
              : status === 413
                ? "O arquivo excede o limite permitido."
                : status === 400
                  ? "Revise os dados informados."
                  : status === 503
                    ? "Serviço indisponível no momento."
                    : "Não foi possível concluir a solicitação.",
    );
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
    this.retryAfter = retryAfter;
    this.issues = issues;
  }
}

/** One instance per authentication/tenant boundary; retirement aborts reads AND mutations. */
export class ApiClient {
  private lifetime = new AbortController();
  private csrf = "";
  private blockedUntil = 0;
  onDenied?: () => void;
  retire() {
    this.lifetime.abort();
    this.csrf = "";
  }
  async request<T>(
    path: string,
    schema: z.ZodType<T>,
    options: {
      method?: string;
      body?: unknown;
      key?: string;
      signal?: AbortSignal;
      timeoutMs?: number;
    } = {},
  ): Promise<T> {
    if (!path.startsWith("/api/v1/") || path.includes(".."))
      throw new Error("Invalid API path");
    const method = options.method ?? "GET";
    if (Date.now() < this.blockedUntil)
      throw new ApiError(
        429,
        "rate_limited",
        null,
        Math.ceil((this.blockedUntil - Date.now()) / 1000),
      );
    const signal = AbortSignal.any([
      this.lifetime.signal,
      AbortSignal.timeout(options.timeoutMs ?? 20000),
      ...(options.signal ? [options.signal] : []),
    ]);
    if (method !== "GET" && !this.csrf) {
      const consumer = path.startsWith("/api/v1/consumer/");
      const result = await this.request(
        consumer ? "/api/v1/consumer/auth/csrf/" : "/api/v1/auth/csrf/",
        z.object({ csrf_token: z.string() }),
        { signal },
      );
      this.csrf = result.csrf_token;
    }
    const multipart = options.body instanceof FormData;
    let response: Response;
    try {
      response = await fetch(path, {
        method,
        signal,
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          Accept: "application/json",
          ...(method !== "GET" ? { "X-CSRFToken": this.csrf } : {}),
          ...(!multipart && method !== "GET"
            ? { "Content-Type": "application/json" }
            : {}),
          ...(options.key ? { "Idempotency-Key": options.key } : {}),
        },
        body:
          method === "GET"
            ? undefined
            : multipart
              ? (options.body as FormData)
              : JSON.stringify(options.body ?? {}),
      });
    } catch (error) {
      if (signal.aborted) throw error;
      throw new ApiError(0, "network_error", null);
    }
    signal.throwIfAborted();
    const payload: unknown =
      response.status === 204
        ? undefined
        : await response.json().catch(() => null);
    signal.throwIfAborted();
    if (!response.ok) {
      const parsed = z.object({ code: z.string() }).safeParse(payload);
      const issues = z
        .object({
          errors: z
            .array(
              z.object({
                line: z.number().int().nonnegative(),
                field: z.string().max(100),
                code: z.string().max(100),
              }),
            )
            .max(1000),
        })
        .safeParse(payload);
      const delay = Number(response.headers.get("Retry-After") ?? 0);
      if (response.status === 429 && Number.isFinite(delay))
        this.blockedUntil = Date.now() + Math.max(0, delay) * 1000;
      if (
        (response.status === 401 || response.status === 403) &&
        !path.includes("/auth/") &&
        path !== "/api/v1/consumer/debts/?limit=1"
      )
        this.onDenied?.();
      throw new ApiError(
        response.status,
        parsed.success ? parsed.data.code : "request_failed",
        response.headers.get("X-Correlation-ID"),
        Number(response.headers.get("Retry-After") ?? 0),
        issues.success ? issues.data.errors : [],
      );
    }
    if (path.endsWith("/login/")) this.csrf = "";
    const result = schema.safeParse(payload);
    if (!result.success)
      throw new ApiError(
        502,
        "invalid_response",
        response.headers.get("X-Correlation-ID"),
      );
    return result.data;
  }
}
