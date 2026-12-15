import { z } from "zod";
export const decimal = z.string().regex(/^-?\d+(?:\.\d+)?$/);
export const debt = z.object({
  id: z.uuid(),
  creditor_name: z.string(),
  outstanding_amount: decimal,
  currency: z.literal("BRL"),
  due_date: z.string(),
  balance_version: z.number().int(),
});
export const page = <T extends z.ZodType>(item: T) =>
  z.object({
    count: z.number().int(),
    offset: z.number().int(),
    limit: z.number().int(),
    results: z.array(item),
  });
export const me = z.object({
  username: z.string(),
  memberships: z.array(
    z.object({
      tenant_id: z.uuid(),
      tenant_name: z.string(),
      role: z.enum(["MANAGER", "OPERATOR"]),
      permissions: z.array(z.string()),
    }),
  ),
});
export const session = z.object({
  id: z.uuid(),
  debt_id: z.uuid(),
  version: z.number().int(),
  status: z.string(),
  expires_at: z.string(),
  expired: z.boolean(),
});
export const payment = z.object({
  kind: z.enum(["CASH", "DOWN_PAYMENT", "INSTALLMENT"]),
  index: z.number().nullable(),
  amount: decimal,
  due_date: z.string(),
});
export const offer = z.object({
  id: z.uuid().optional(),
  session_version: z.number().int().optional(),
  status: z.string().optional(),
  expires_at: z.string().optional(),
  reason: z.string().optional(),
  options: z
    .array(
      z.object({
        id: z.uuid(),
        mode: z.enum(["CASH", "INSTALLMENTS"]),
        discount_pct: decimal,
        exact_total: decimal,
        payable_total: decimal,
        rounding_adjustment: decimal,
        down_payment: decimal,
        payments: z.array(payment),
      }),
    )
    .optional(),
});
export const terms = z.object({
  creditor_name: z.string(),
  debt_reference: z.string(),
  session_id: z.uuid(),
  session_version: z.number().int(),
  revision_id: z.uuid(),
  option_id: z.uuid(),
  schema_version: z.literal(1),
  original_amount: decimal,
  exact_total: decimal,
  payable_total: decimal,
  conversion_adjustment: decimal,
  down_payment: decimal,
  mode: z.enum(["CASH", "INSTALLMENTS"]),
  expires_at: z.string(),
  consent_text: z.string(),
  payments: z.array(payment.extend({ sequence: z.number().int() })),
});
export const presentation = z.object({
  terms,
  terms_hash: z.string().regex(/^[0-9a-f]{64}$/),
});
export const receipt = z.object({
  agreement_id: z.uuid(),
  accepted_at: z.string(),
  terms_hash: z.string(),
  terms,
});
export const agreement = z.object({
  id: z.uuid(),
  status: z.string(),
  version: z.number().int(),
  receipt,
});
export const agreementSummary = z.object({
  id: z.uuid(),
  session_id: z.uuid(),
  status: z.string(),
  payable_total: decimal,
  created_at: z.string(),
});
