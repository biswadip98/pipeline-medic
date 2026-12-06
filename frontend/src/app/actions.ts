"use server";

import { redirect } from "next/navigation";

import { checkToken } from "@/lib/api";
import { clearToken, saveToken } from "@/lib/session";

export interface LoginState {
  error: string | null;
}

const MESSAGES = {
  empty: "Paste your API token to sign in.",
  invalid: "That token was not accepted. Check it, or ask an admin for a new one.",
  unreachable: "Cannot reach the API. Start it with make api, then try again.",
  error: "The API answered with an error. Try again in a moment.",
} as const;

// The result never contains the token, so it cannot be sent back to the browser
export async function login(
  _previous: LoginState,
  form: FormData,
): Promise<LoginState> {
  const token = String(form.get("token") ?? "").trim();
  if (!token || token.length > 200) return { error: MESSAGES.empty };
  const result = await checkToken(token);
  if (result !== "ok") return { error: MESSAGES[result] };
  await saveToken(token);
  redirect("/");
}

export async function logout(): Promise<void> {
  await clearToken();
  redirect("/login");
}
