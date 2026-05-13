import { Dashboard } from "@/components/Dashboard";
import { HelpOverlay } from "@/components/HelpOverlay";
import { Sidebar } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";
import { useGlobalShortcuts, useShortcut } from "@/hooks/useShortcuts";
import { useDashboardWebSocket } from "@/hooks/useWebSocket";
import { ReviewPage } from "@/review/ReviewPage";
import { useShortcutStore } from "@/store/shortcuts";
import { useUiStore } from "@/store/ui";

export default function App() {
  useGlobalShortcuts();
  useDashboardWebSocket();

  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);
  const setActiveBucket = useUiStore((s) => s.setActiveBucket);
  const toggleHelp = useShortcutStore((s) => s.toggleHelp);

  useShortcut({
    key: "?",
    label: "Show keyboard shortcuts",
    handler: toggleHelp,
  });
  useShortcut({
    key: "r",
    label: "Jump to review queue",
    handler: () => {
      setView("review");
      setActiveBucket("review");
    },
  });
  useShortcut({
    key: "Escape",
    label: "Back to dashboard from review",
    handler: () => setView("dashboard"),
  });

  return (
    <div className="flex h-full flex-col">
      <TopBar />
      <div className="flex flex-1 overflow-hidden">
        <Sidebar />
        {view === "review" ? <ReviewPage /> : <Dashboard />}
      </div>
      <HelpOverlay />
    </div>
  );
}
