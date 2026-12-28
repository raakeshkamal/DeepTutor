/** Recovery ownership for the single-user local workspace. */
export const RECOVERY_PRINCIPAL_CHANGED = "deeptutor:recovery-principal-changed";
const PRINCIPAL = "single-user";

export function recoveryPrincipal(): string {
  return PRINCIPAL;
}

export function updateRecoveryPrincipal(_status: unknown): void {}
