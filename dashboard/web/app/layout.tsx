import type { Metadata } from "next";
import Sidebar from "@/components/Sidebar";
import { currentUser } from "@/lib/auth";
import "./globals.css";

export const metadata: Metadata = {
  title: "Project & Modification",
  description: "LASER / UIC project, modification and store-issue jobs, equipment master and manpower",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const user = await currentUser().catch(() => null);
  if (!user || user.must_change) {          // login / set-password screens: no menu
    return (
      <html lang="en">
        <body><main className="min-h-screen bg-[var(--soft)] p-4">{children}</main></body>
      </html>
    );
  }
  return (
    <html lang="en">
      <body>
        <div className="flex min-h-screen">
          <Sidebar user={{ name: user.name, role: user.role }} />
          <main className="min-w-0 flex-1 bg-[var(--soft)] p-4 pt-16 md:p-6">{children}</main>
        </div>
      </body>
    </html>
  );
}
