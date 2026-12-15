import type { z } from "zod";
import type { components } from "./openapi";
import type { debt, me, session, terms, agreementSummary } from "./contracts";
import type { recoverySchema } from "../features/backoffice/Dashboard";
type Assert<T extends true> = T;
export type RecoveryContract = Assert<
  z.infer<
    typeof recoverySchema
  > extends components["schemas"]["RecoveryResponse"]
    ? true
    : false
>;
// Build-time checks complement runtime Zod parsing. These are minimised UI projections.
export type DebtContract = Assert<
  z.infer<typeof debt> extends components["schemas"]["ConsumerDebtResponse"]
    ? true
    : false
>;
export type IdentityContract = Assert<
  z.infer<typeof me> extends components["schemas"]["ContextResponse"]
    ? true
    : false
>;
export type SessionContract = Assert<
  z.infer<typeof session> extends Pick<
    components["schemas"]["SessionResponse"],
    keyof z.infer<typeof session>
  >
    ? true
    : false
>;
export type TermsContract = Assert<
  z.infer<typeof terms> extends Pick<
    components["schemas"]["TermsResponse"],
    keyof z.infer<typeof terms>
  >
    ? true
    : false
>;
export type AgreementListContract = Assert<
  z.infer<
    typeof agreementSummary
  > extends components["schemas"]["AgreementSummary"]
    ? true
    : false
>;
