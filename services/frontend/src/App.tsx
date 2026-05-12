import { Dashboard } from "@/components/Dashboard";
import { HelpOverlay } from "@/components/HelpOverlay";
import { Sidebar } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";
import { useGlobalShortcuts, useShortcut } from "@/hooks/useShortcuts";
import { useDashboardWebSocket } from "@/hooks/useWebSocket";
import { useShortcutStore } from "@/store/shortcuts";

export default function App() {
  useGlobalShortcuts();
  useDashboardWebSocket();

  const toggleHelp = useShortcutStore((s) => s.toggleHelp);
  useShortcut({
    key: "?",
    label: "Show keyboard shortcuts",
    handler: toggleHelp,
  });

  return (
    <div className="flex h-full flex-col">
      <TopBar />
      <div className="flex flex-1 overflow-hidden">
        <Sidebar />
        <Dashboard />
      </div>
      <HelpOverlay />
    </div>
  );
}
