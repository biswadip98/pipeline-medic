"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { devTokenLogin } from "@/lib/config";
import { IDLE, type ActionState, type DuplicateNote } from "@/lib/action-state";
import { apiDelete, apiLook, apiPost, checkToken, signOutOnServer } from "@/lib/api";
import { refusalMessage } from "@/lib/refusal";
import { clearToken, readToken, saveToken } from "@/lib/session";

export interface LoginState {
  error: string | null;
}

const MESSAGES = {
  off: "Token sign-in is turned off. Sign in with GitHub.",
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
  // Hiding the form is not enough: the action itself must refuse too
  if (!devTokenLogin()) return { error: MESSAGES.off };
  const token = String(form.get("token") ?? "").trim();
  if (!token || token.length > 200) return { error: MESSAGES.empty };
  const result = await checkToken(token);
  if (result !== "ok") return { error: MESSAGES[result] };
  await saveToken(token);
  redirect("/");
}

export async function logout(): Promise<void> {
  const token = await readToken();
  if (token) await signOutOnServer(token);
  await clearToken();
  redirect("/login");
}

// Everything below only forwards to the API with the cookie's token. The API
// decides whether the role may do it; hiding buttons is not the protection.

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const HASH = /^[0-9a-f]{64}$/;

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

// Incidents for this very PR and commit, if the API says there are any. Anything
// odd (no answer, a different shape) means no warning: the report goes ahead.
async function duplicatesOf(pr: number): Promise<DuplicateNote[]> {
  const { status, data } = await apiLook(`/pull-requests/${pr}/incidents`);
  if (status !== 200 || typeof data !== "object" || data === null) return [];
  const found = (data as { duplicates?: unknown }).duplicates;
  if (!Array.isArray(found)) return [];
  return found.flatMap((item: unknown): DuplicateNote[] => {
    const entry = item as Partial<DuplicateNote> | null;
    return entry &&
      typeof entry.id === "string" &&
      UUID.test(entry.id) &&
      typeof entry.status === "string" &&
      typeof entry.created_at === "string"
      ? [{ id: entry.id, status: entry.status, created_at: entry.created_at }]
      : [];
  });
}

export async function reportIncident(
  _previous: ActionState,
  form: FormData,
): Promise<ActionState> {
  const pr = Number(text(form, "pr"));
  if (!Number.isInteger(pr) || pr < 1) {
    return { ...IDLE, error: "Enter the pull request number, such as 13." };
  }
  // Warn first, once: "confirm_pr" says this PR's warning was already seen
  if (text(form, "confirm_pr") !== String(pr)) {
    const duplicates = await duplicatesOf(pr);
    if (duplicates.length > 0) return { ...IDLE, pr, duplicates };
  }
  const { status, data } = await apiPost("/incidents", { pr_number: pr });
  // 502: the agent failed, but the incident exists and says so
  const id =
    typeof data === "object" && data !== null
      ? ((data as { id?: unknown; detail?: { incident_id?: unknown } }).id ??
        (data as { detail?: { incident_id?: unknown } }).detail?.incident_id)
      : null;
  if ((status === 201 || status === 502) && typeof id === "string" && UUID.test(id)) {
    redirect(`/incidents/${id}`);
  }
  return { ...IDLE, error: refusalMessage(status, data) };
}

export async function approveProposal(
  _previous: ActionState,
  form: FormData,
): Promise<ActionState> {
  const incident = text(form, "incident_id");
  const proposal = text(form, "proposal_id");
  const hash = text(form, "proposal_hash");
  if (!UUID.test(incident) || !UUID.test(proposal) || !HASH.test(hash)) {
    return { ...IDLE, error: "This page is out of date. Reload it and try again." };
  }
  const { status, data } = await apiPost(`/incidents/${incident}/approve`, {
    proposal_id: proposal,
    proposal_hash: hash,
  });
  if (status === 200 || status === 201) {
    revalidatePath(`/incidents/${incident}`);
    return { error: null, done: true };
  }
  return { ...IDLE, error: refusalMessage(status, data) };
}

export async function rejectProposal(
  _previous: ActionState,
  form: FormData,
): Promise<ActionState> {
  const incident = text(form, "incident_id");
  const reason = text(form, "reason");
  if (!UUID.test(incident)) {
    return { ...IDLE, error: "This page is out of date. Reload it and try again." };
  }
  if (!reason || reason.length > 1000) {
    return { ...IDLE, error: "Give a reason of 1 to 1000 characters." };
  }
  const { status, data } = await apiPost(`/incidents/${incident}/reject`, { reason });
  if (status === 200 || status === 201) {
    revalidatePath(`/incidents/${incident}`);
    return { error: null, done: true };
  }
  return { ...IDLE, error: refusalMessage(status, data) };
}

// Runs the agent again on the same incident, at the PR's current commit. The API
// decides whether it is allowed (expired or declined, and the role).
export async function rerunIncident(
  _previous: ActionState,
  form: FormData,
): Promise<ActionState> {
  const incident = text(form, "incident_id");
  if (!UUID.test(incident)) {
    return { ...IDLE, error: "This page is out of date. Reload it and try again." };
  }
  const { status, data } = await apiPost(`/incidents/${incident}/rerun`, {});
  // 502: the agent failed, but the incident exists and now says so
  if (status === 200 || status === 502) revalidatePath(`/incidents/${incident}`);
  if (status === 200) return { error: null, done: true };
  if (status === 502) return { ...IDLE, error: "The agent failed on this run. Try again in a moment." };
  return { ...IDLE, error: refusalMessage(status, data) };
}

// Admin only (the API checks): remove one memory. The id is checked here too, so
// nothing but a UUID can become part of the address.
export async function deleteMemory(
  _previous: ActionState,
  form: FormData,
): Promise<ActionState> {
  const id = text(form, "memory_id");
  if (!UUID.test(id)) {
    return { ...IDLE, error: "This page is out of date. Reload it and try again." };
  }
  const { status, data } = await apiDelete(`/memories/${id}`);
  if (status === 204 || status === 404) {
    revalidatePath("/memories");
    return { error: null, done: true };
  }
  if (status === 503) return { ...IDLE, error: "Memory is not available. Try again later." };
  return { ...IDLE, error: refusalMessage(status, data) };
}
