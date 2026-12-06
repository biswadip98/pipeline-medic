import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-md space-y-3 pt-12 text-center">
      <h1 className="text-balance text-xl font-semibold">Incident Not Found</h1>
      <p className="text-sm text-muted-foreground">
        It may not exist, or the link may be wrong.{" "}
        <Link href="/" className="underline underline-offset-4">
          Back to all incidents
        </Link>
        .
      </p>
    </div>
  );
}
