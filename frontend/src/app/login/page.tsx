import { LoginForm } from "@/components/login-form";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export const metadata = { title: "Sign In · PipelineMedic" };

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ expired?: string }>;
}) {
  const { expired } = await searchParams;
  return (
    <div className="mx-auto w-full max-w-sm pt-12">
      <Card>
        <CardHeader>
          <CardTitle>
            <h1 className="text-lg">Sign In</h1>
          </CardTitle>
          <CardDescription>
            Paste the API token from <code translate="no">medic-admin</code>. It is kept in
            a secure cookie on the server, and this page never sees it again.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <LoginForm expired={expired === "1"} />
        </CardContent>
      </Card>
    </div>
  );
}
