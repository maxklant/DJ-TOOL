import { Moon, Sun } from "@/components/icons";
import { useShortcut } from "@/hooks/useShortcuts";
import { useThemeStore } from "@/store/theme";

export function ThemeToggle() {
  const mode = useThemeStore((s) => s.mode);
  const toggle = useThemeStore((s) => s.toggle);

  useShortcut({
    key: "t",
    label: "Toggle theme",
    handler: toggle,
  });

  const isDark =
    mode === "dark" ||
    (mode === "system" &&
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-color-scheme: dark)").matches);

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
      className="rounded-md p-2 hover:bg-neutral-100 dark:hover:bg-neutral-800"
    >
      {isDark ? <Moon className="h-5 w-5" /> : <Sun className="h-5 w-5" />}
    </button>
  );
}
