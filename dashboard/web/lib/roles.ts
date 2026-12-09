// Shared by the buttons (client) and the server check. No imports: safe in client components.
type Action = "APPROVED" | "NOT_APPROVED" | "TO_MD" | "RESET" | "NOTE";

/** What a login may press on a job in a given status (same rule for the buttons and the server). */
export function allowed(role: string, status: string): Action[] {
  const open = status === "PENDING" || status === "NOT APPROVED";
  if (role === "admin") {
    if (open) return ["APPROVED", "NOT_APPROVED", "TO_MD", "NOTE"];
    if (status === "WITH MD SIR") return ["APPROVED", "NOT_APPROVED", "RESET", "NOTE"];
    if (status === "APPROVED") return ["RESET", "NOTE"];
    return ["NOTE"];
  }
  if (role === "approver") {                      // Shambhu da: approve himself or move to MD sir; MD's jobs wait for MD
    if (open) return ["APPROVED", "NOT_APPROVED", "TO_MD", "NOTE"];
    return ["NOTE"];
  }
  if (role === "md") {                            // MD sir: final approval
    if (open || status === "WITH MD SIR") return ["APPROVED", "NOT_APPROVED", "NOTE"];
    return ["NOTE"];
  }
  return [];
}

