import { AuthHashHandler } from "@/components/auth-hash-handler";
import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CareerPilot — AI Career Co-Pilot",
  description:
    "Find eligible remote jobs, understand why each fits, and approve grounded tailored applications.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <AuthHashHandler />
        {children}
      </body>
    </html>
  );
}
