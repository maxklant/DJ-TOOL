// 3-region layout: top bar (fixed), main row (sidebar + content),
// bottom log drawer (collapsible). Rekordbox-style frame.
import type { ReactNode } from "react";

import { LogDrawer } from "@/layout/LogDrawer";
import { Sidebar } from "@/layout/Sidebar";
import { TopBar } from "@/layout/TopBar";

interface Props {
  children: ReactNode;
}

export function AppShell({ children }: Props) {
  return (
    <div className="flex h-full flex-col bg-surface-base text-neutral-100">
      <TopBar />
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <Sidebar />
        <main className="min-w-0 flex-1 overflow-y-auto">{children}</main>
      </div>
      <LogDrawer />
    </div>
  );
}
