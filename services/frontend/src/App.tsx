import { AppShell } from "@/layout/AppShell";
import { useGlobalShortcuts, useShortcut } from "@/hooks/useShortcuts";
import { useDashboardWebSocket } from "@/hooks/useWebSocket";
import { HelpOverlay } from "@/components/HelpOverlay";
import { Collection } from "@/pages/Collection";
import { Sets } from "@/pages/Sets";
import { Wanted } from "@/pages/Wanted";
import { Home } from "@/pages/Home";
import { Library } from "@/pages/Library";
import { Logs } from "@/pages/Logs";
import { Playlist } from "@/pages/Playlist";
import { Review } from "@/pages/Review";
import { ReviewDetail } from "@/pages/ReviewDetail";
import { Settings } from "@/pages/Settings";
import { Stats } from "@/pages/Stats";
import { TrackDetail } from "@/pages/TrackDetail";
import { useShortcutStore } from "@/store/shortcuts";
import { useUiStore } from "@/store/ui";

export default function App() {
  useGlobalShortcuts();
  useDashboardWebSocket();

  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);
  const setActiveBucket = useUiStore((s) => s.setActiveBucket);
  const toggleHelp = useShortcutStore((s) => s.toggleHelp);
  const toggleLogDrawer = useUiStore((s) => s.toggleLogDrawer);

  useShortcut({ key: "?", label: "Show keyboard shortcuts", handler: toggleHelp });
  useShortcut({ key: "h", label: "Go home", handler: () => setView("home") });
  useShortcut({ key: "l", label: "Open library", handler: () => setView("library") });
  useShortcut({ key: "c", label: "Open NAS collection", handler: () => setView("collection") });
  useShortcut({ key: "b", label: "Open set builder", handler: () => setView("sets") });
  useShortcut({ key: "w", label: "Open wanted list", handler: () => setView("wanted") });
  useShortcut({
    key: "r",
    label: "Jump to review queue",
    handler: () => {
      setView("review");
      setActiveBucket("review");
    },
  });
  useShortcut({ key: "s", label: "Settings", handler: () => setView("settings") });
  useShortcut({ key: "g", label: "Logs", handler: () => setView("logs") });
  useShortcut({ key: "`", label: "Toggle log drawer", handler: toggleLogDrawer });
  useShortcut({ key: "Escape", label: "Back to home", handler: () => setView("home") });

  return (
    <AppShell>
      {view === "home" && <Home />}
      {view === "library" && <Library />}
      {view === "collection" && <Collection />}
      {view === "sets" && <Sets />}
      {view === "wanted" && <Wanted />}
      {view === "playlist" && <Playlist />}
      {view === "review" && <Review />}
      {view === "review-detail" && <ReviewDetail />}
      {view === "track-detail" && <TrackDetail />}
      {view === "settings" && <Settings />}
      {view === "logs" && <Logs />}
      {view === "stats" && <Stats />}
      <HelpOverlay />
    </AppShell>
  );
}
