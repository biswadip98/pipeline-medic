// Same rules as the backend (D31). Used only to hide buttons; the API enforces them.
export const canReport = (role: string): boolean =>
  ["investigator", "approver", "admin"].includes(role);

// Memories feed later prompts, so only admins see and delete them (D41)
export const canManageMemory = (role: string): boolean => role === "admin";

// Exactly "approver": an admin does not sign off fixes
export const canDecide = (role: string): boolean => role === "approver";

// Run the agent again on an expired or declined incident: whoever may report one
export const canRerun = canReport;
