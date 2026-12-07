import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";

import { AppSidebar } from "@/components/app-sidebar";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import "./globals.css";

const geistSans = Geist({ variable: "--font-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "DeepResearch Studio",
  description: "Autonomous, evidence-grounded AI research workspace",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`dark ${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="h-full bg-background text-foreground">
        <TooltipProvider delayDuration={300}>
          <div className="flex h-full">
            <AppSidebar />
            <main className="min-w-0 flex-1 overflow-y-auto">{children}</main>
          </div>
          <Toaster position="bottom-right" theme="dark" richColors closeButton />
        </TooltipProvider>
      </body>
    </html>
  );
}
