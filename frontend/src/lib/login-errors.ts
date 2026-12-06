// What the login page may say about ?error=. Fixed texts only: nothing from the
// address is ever shown, so a crafted link cannot put words on the page
export const LOGIN_ERRORS: Record<string, string> = {
  not_configured: "GitHub sign-in is not set up on this server. Ask an admin.",
  denied: "GitHub sign-in was cancelled.",
  state: "The sign-in did not match this browser. Start again.",
  github: "GitHub did not complete the sign-in. Try again.",
  refused:
    "This GitHub account is not linked to a PipelineMedic user. Ask an admin to run medic-admin link-github.",
  invalid: "GitHub did not accept the sign-in. Try again.",
  unreachable: "Cannot reach the API. Start it with make api, then try again.",
  failed: "The API could not finish the sign-in. Try again in a moment.",
};

export function loginError(code: string | undefined): string | null {
  return code && Object.hasOwn(LOGIN_ERRORS, code) ? LOGIN_ERRORS[code] : null;
}
