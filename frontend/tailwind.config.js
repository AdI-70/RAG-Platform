/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["'Plus Jakarta Sans'", "Inter", "system-ui", "sans-serif"],
        mono: ["'JetBrains Mono'", "monospace"],
      },
      colors: {
        accent: {
          DEFAULT: "#5b5bd6",
          lt:      "#818cf8",
        },
      },
      animation: {
        "fade-up": "fadeUp .22s ease forwards",
        "dot-pulse": "dotPulse 1.4s ease-in-out infinite",
      },
      keyframes: {
        fadeUp: {
          "0%":   { opacity: "0", transform: "translateY(7px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        dotPulse: {
          "0%, 100%": { opacity: ".25", transform: "scale(.85)" },
          "50%":       { opacity: "1",   transform: "scale(1)"   },
        },
      },
    },
  },
  plugins: [
    require("@tailwindcss/typography"),
  ],
};
