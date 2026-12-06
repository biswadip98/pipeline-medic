// Turns an API error answer into one sentence for a person.
// The backend's own messages are fixed texts (never model or log text), so they
// are shown as they are.
export function refusalMessage(status: number, data: unknown): string {
  if (status === 0) return "Cannot reach the API. Start it with make api, then try again.";
  const detail =
    typeof data === "object" && data !== null && "detail" in data
      ? (data as { detail: unknown }).detail
      : null;
  if (typeof detail === "object" && detail !== null && !Array.isArray(detail)) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && message) return capitalise(message);
  }
  if (status === 403) return "Your role is not allowed to do this.";
  if (status === 422) return "The API did not accept that input. Check it and try again.";
  if (typeof detail === "string" && detail) return capitalise(detail);
  return `The API refused the request (status ${status}).`;
}

function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".");
}
