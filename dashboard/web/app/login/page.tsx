import { Suspense } from "react";
import { LoginForm } from "@/components/auth/AuthForm";

export const dynamic = "force-dynamic";

export default function LoginPage() {
  return (
    <div className="flex min-h-[80vh] items-center justify-center">
      <div className="panel w-full max-w-sm p-6">
        <div className="mb-1 text-xl font-bold">Project &amp; Modification</div>
        <div className="mb-5 text-[13px] muted">LASER · UIC jobs and approvals</div>
        <Suspense><LoginForm /></Suspense>
      </div>
    </div>
  );
}
