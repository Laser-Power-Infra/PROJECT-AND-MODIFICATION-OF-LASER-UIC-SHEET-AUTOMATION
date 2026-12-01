import type { Metadata } from "next";
import Sidebar from "@/components/Sidebar";
import "./globals.css";

export const metadata: Metadata = {
  title: "Project & Modification",
  description: "LASER / UIC project, modification and store-issue jobs, equipment master and manpower",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="flex min-h-screen">
          <Sidebar />
          <main className="min-w-0 flex-1 bg-[var(--soft)] p-4 pt-16 md:p-6">{children}</main>
        </div>
      </body>
    </html>
  );
}
