// Same rules as the backend (D31). Used only to hide buttons; the API enforces them.
export const canReport = (role: string): boolean =>
  ["investigator", "approver", "admin"].includes(role);

// Exactly "approver": an admin does not sign off fixes
export const canDecide = (role: string): boolean => role === "approver";
