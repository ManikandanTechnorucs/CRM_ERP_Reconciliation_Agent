/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#0f2744",
        tide: "#0f6e6b",
        mist: "#f4f5f7",
        line: "#e4e7ec",
        brand: {
          DEFAULT: "#6B5CE7",
          soft: "#F1EFFC",
          muted: "#8B7FF0",
        },
      },
      fontFamily: {
        sans: ["Segoe UI", "Tahoma", "Noto Sans Arabic", "Calibri", "sans-serif"],
      },
      boxShadow: {
        soft: "0 1px 2px rgba(16, 24, 40, 0.04), 0 4px 16px rgba(16, 24, 40, 0.04)",
      },
    },
  },
  plugins: [],
};
