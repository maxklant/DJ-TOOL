import type { Config } from "tailwindcss";

// Pro DJ console palette — dark-first, neon accent, monospaced metadata.
// Calibrated for Rekordbox-style information density: high-contrast borders,
// dense typography, minimal whitespace. Audio-software vibe.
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
        // Surface stack — deeper-blacks the further from focus you get.
        surface: {
          base: "#0a0b0e",       // app background
          panel: "#13151a",      // sidebar / log drawer
          card: "#181a20",       // cards, raised tiles
          row: "#1d2027",        // table rows
          hover: "#252934",      // hover state
          border: "#2a2f3a",     // dividing lines (slightly lighter than card)
          input: "#0f1116",      // inset wells (inputs)
        },
        // Neon accents — used sparingly for state + interaction.
        accent: {
          DEFAULT: "#00d9ff",    // cyan-ish, signature
          soft: "#7be8ff",
          deep: "#0099b8",
        },
        signal: {
          go: "#22d97f",         // success / ready / exported
          warn: "#ffb547",       // review / pending / suspicious
          stop: "#ff5a6c",       // failed / rejected
          info: "#7d8aff",       // in-progress / processing
          dim: "#5b6271",        // idle / unknown
        },
        bucket: {
          pending: "#5b6271",
          progress: "#7d8aff",
          review: "#ffb547",
          failed: "#ff5a6c",
          done: "#22d97f",
        },
        // Camelot wheel hues (subtle, used only in BPM/key badges)
        key: {
          a: "#7be8ff",          // minor side cool
          b: "#ffb547",          // major side warm
        },
      },
      fontFamily: {
        sans: ['"Inter"', "system-ui", "sans-serif"],
        // Monospaced metadata is the Rekordbox tell — used for BPM, key,
        // bitrate, durations, scores, all numeric fields.
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      fontSize: {
        // Compact size scale — Rekordbox-style data density.
        "2xs": ["10px", "14px"],
        xs: ["11px", "16px"],
        sm: ["12px", "18px"],
        base: ["13px", "20px"],
        lg: ["15px", "22px"],
        xl: ["18px", "26px"],
        "2xl": ["22px", "30px"],
        "3xl": ["28px", "36px"],
      },
      boxShadow: {
        // Hard inner shadow for wells, soft outer for elevated cards.
        well: "inset 0 0 0 1px rgba(255,255,255,0.04)",
        card: "0 1px 0 rgba(255,255,255,0.04), 0 8px 24px -12px rgba(0,0,0,0.6)",
        glow: "0 0 0 1px rgba(0,217,255,0.4), 0 4px 16px -8px rgba(0,217,255,0.4)",
        glowGo: "0 0 0 1px rgba(34,217,127,0.4), 0 4px 16px -8px rgba(34,217,127,0.4)",
      },
      backgroundImage: {
        "grid-fade":
          "radial-gradient(circle at 50% 0%, rgba(0,217,255,0.06) 0%, transparent 60%)",
      },
      animation: {
        "pulse-slow": "pulse 3s ease-in-out infinite",
        "scan": "scan 2.5s ease-in-out infinite",
      },
      keyframes: {
        scan: {
          "0%, 100%": { opacity: "0.3" },
          "50%": { opacity: "1" },
        },
      },
    },
  },
  plugins: [],
};

export default config;
