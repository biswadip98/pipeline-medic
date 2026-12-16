// An earlier incident for the same PR and commit, shown before a new one is made
export interface DuplicateNote {
  id: string;
  status: string;
  created_at: string;
}

export interface ActionState {
  error: string | null;
  done: boolean;
  // Set when the report was held back: the PR the warning is about, and what exists
  pr?: number;
  duplicates?: DuplicateNote[];
}

export const IDLE: ActionState = { error: null, done: false };
