/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        term: { bg: "#000000", panel: "#0b0b0b", line: "#262626", amber: "#ffb000", green: "#00d26a", red: "#ff4d4f", dim: "#8a8a8a", blue: "#4fc3f7" },
      },
      fontFamily: { mono: ["IBM Plex Mono", "Consolas", "Menlo", "monospace"] },
    },
  },
  plugins: [],
};
