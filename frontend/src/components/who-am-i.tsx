import type { Me } from "@/lib/types";

// Shows who is signed in and how. Only text from the API, escaped by React
export function WhoAmI({ me }: { me: Me }) {
  return (
    <p className="text-sm text-muted-foreground" data-testid="who-am-i">
      <span translate="no" className="font-medium text-foreground">
        {me.name}
      </span>
      {" · "}
      {me.role}
      {" · via "}
      {me.via === "github" ? "GitHub" : "token"}
    </p>
  );
}
