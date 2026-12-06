export interface ActionState {
  error: string | null;
  done: boolean;
}

export const IDLE: ActionState = { error: null, done: false };
