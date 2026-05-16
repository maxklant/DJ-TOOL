import { Menu } from "@/components/icons";
import { GearLever } from "@/components/GearLever";
import { PlaylistImporter } from "@/components/PlaylistImporter";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useUiStore } from "@/store/ui";

export function TopBar() {
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-neutral-200 bg-white/80 px-4 backdrop-blur dark:border-neutral-800 dark:bg-neutral-950/80">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={toggleSidebar}
          aria-label="Toggle sidebar"
          className="rounded-md p-2 hover:bg-neutral-100 md:hidden dark:hover:bg-neutral-800"
        >
          <Menu className="h-5 w-5" />
        </button>
        <span className="font-mono text-sm font-semibold tracking-tight">
          <span className="text-accent">dj</span>-tool
        </span>
      </div>
      <div className="flex items-center gap-2">
        <PlaylistImporter />
        <GearLever />
        <ThemeToggle />
      </div>
    </header>
  );
}
