import { redirect } from "next/navigation";
import { PasswordForm } from "@/components/auth/AuthForm";
import { currentUser } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function PasswordPage() {
  const u = await currentUser();
  if (!u) redirect("/login");
  return (
    <div className="flex min-h-[80vh] items-center justify-center">
      <div className="panel w-full max-w-sm p-6">
        <div className="mb-1 text-xl font-bold">{u.must_change ? "Set your own password" : "Change password"}</div>
        <div className="mb-5 text-[13px] muted">
          {u.name} ({u.username}){u.must_change ? " · the password you got is one-time; choose your own now." : ""}
        </div>
        <PasswordForm first={u.must_change} />
      </div>
    </div>
  );
}
