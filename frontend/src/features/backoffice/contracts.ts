import { z } from "zod";
import { decimal } from "../../shared/contracts";
export const portfolioSchema = z.object({
  id: z.uuid(),
  creditor_id: z.uuid(),
  name: z.string(),
  external_reference: z.string(),
  status: z.string(),
});
export const debtSchema = z.object({
  id: z.uuid(),
  creditor_id: z.uuid(),
  portfolio_id: z.uuid(),
  external_reference: z.string(),
  outstanding_amount: decimal,
  balance_version: z.number().int(),
  status: z.string(),
  due_date: z.string(),
});
export const versionSchema = z.object({
  id: z.uuid(),
  version: z.number().int(),
  status: z.string(),
  terms: z.object({
    discount_min_pct: decimal,
    discount_initial_pct: decimal,
    discount_max_pct: decimal,
    max_installments: z.number().int(),
    min_installment_amount: decimal,
    min_down_payment_pct: decimal,
    first_payment_max_days: z.number().int(),
    offer_expiry_hours: z.number().int(),
    currency: z.literal("BRL"),
  }),
  criteria: z.object({
    min_overdue_days: z.number().nullable().optional(),
    max_overdue_days: z.number().nullable().optional(),
    min_outstanding_amount: decimal.nullable().optional(),
    max_outstanding_amount: decimal.nullable().optional(),
  }),
  priority: z.number().int(),
  effective_from: z.string().nullable(),
  effective_until: z.string().nullable(),
});
export const policySchema = z.object({
  id: z.uuid(),
  creditor_id: z.uuid(),
  portfolio_id: z.uuid().nullable(),
  name: z.string(),
  external_reference: z.string(),
  enabled: z.boolean(),
  latest_version: versionSchema,
});
