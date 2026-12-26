/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#090909",
        bureau: "#FFCF23",
        spark: "#F0B214",
        sun: "#FBEEA8",
        mist: "#F1F0EA",
        date: "#DAD7C8",
        line: "#DAD7C8",
        paper: "#FFFFFF",
      },
      fontFamily: {
        sans: ["Segoe UI", "Tahoma", "Noto Sans Arabic", "Calibri", "sans-serif"],
      },
    },
  },
  plugins: [],
};
