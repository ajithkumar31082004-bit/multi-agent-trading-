/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        mono: [
          "JetBrains Mono",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace",
        ],
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
      },
      keyframes: {
        "border-flash": {
          "0%": { boxShadow: "0 0 0 1px rgba(16, 185, 129, 0.75)" },
          "100%": { boxShadow: "0 0 0 0 rgba(16, 185, 129, 0)" },
        },
        "border-flash-rose": {
          "0%": { boxShadow: "0 0 0 1px rgba(244, 63, 94, 0.85)" },
          "100%": { boxShadow: "0 0 0 0 rgba(244, 63, 94, 0)" },
        },
      },
      animation: {
        "border-flash": "border-flash 750ms ease-out",
        "border-flash-rose": "border-flash-rose 900ms ease-out",
      },
    },
  },
  plugins: [],
};
