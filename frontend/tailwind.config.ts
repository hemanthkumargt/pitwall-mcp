import type { Config } from "tailwindcss";
export default {
  content: ["./app/**/*.{ts,tsx}"],
  theme: { extend: { colors: { carbon: "#07080B", papaya: "#FF8000", rbcyan: "#00D2BE", crimson: "#FF2800" },
    fontFamily: { mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"] } } },
  plugins: [],
} satisfies Config;
