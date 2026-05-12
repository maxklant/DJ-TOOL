import type { Config } from "tailwindcss";

// Breakpoints resolved 2026-05-12 per open-questions.md:
// Tailwind defaults — dashboard renders cleanly at every tier. Below `md`
// the sidebar becomes a slide-in drawer; below `lg` queue panels stack.
const config: Config = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    screens: {
      sm: "640px",
      md: "768px",
      lg: "1024px",
      xl: "1280px",
      "2xl": "1536px",
    },
    extend: {
      colors: {
        // Brand palette — single accent so the UI doesn't fight the audio
        // waveforms in Chain 11.
        accent: {
          DEFAULT: "#7c5cff",
          soft: "#c2b3ff",
          deep: "#4f37c2",
        },
        bucket: {
          pending: "#64748b",
          progress: "#0ea5e9",
          review: "#f59e0b",
          failed: "#ef4444",
          done: "#10b981",
        },
      },
      fontFamily: {
        sans: ['"Inter"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;
