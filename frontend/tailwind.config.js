/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "-apple-system", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        brand: {
          50: "#ecfdf5",
          100: "#d1fae5",
          200: "#a7f3d0",
          300: "#6ee7b7",
          400: "#34d399",
          500: "#10b981",
          600: "#059669",
          700: "#047857",
          800: "#065f46",
          900: "#064e3b",
          950: "#022c22",
        },
        ink: {
          900: "#0b1220",
          800: "#131c31",
          700: "#1e293b",
        },
      },
      boxShadow: {
        soft: "0 2px 10px -2px rgba(11, 18, 32, 0.05), 0 1px 3px rgba(11, 18, 32, 0.04)",
        card: "0 8px 30px -12px rgba(11, 18, 32, 0.08), 0 2px 6px -2px rgba(11, 18, 32, 0.04)",
        lift: "0 16px 40px -16px rgba(5, 150, 105, 0.22), 0 4px 12px -4px rgba(11, 18, 32, 0.08)",
        glow: "0 0 0 1px rgba(16, 185, 129, 0.35), 0 10px 30px -10px rgba(16, 185, 129, 0.28)",
      },
      keyframes: {
        shimmer: {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
        float: {
          "0%, 100%": { transform: "translateY(0px)" },
          "50%": { transform: "translateY(-8px)" },
        },
        radar: {
          "0%": { transform: "scale(0.8)", opacity: "0.9" },
          "100%": { transform: "scale(2.6)", opacity: "0" },
        },
        dash: {
          "0%": { strokeDashoffset: "24" },
          "100%": { strokeDashoffset: "0" },
        },
      },
      animation: {
        shimmer: "shimmer 1.8s linear infinite",
        float: "float 5s ease-in-out infinite",
        radar: "radar 1.8s cubic-bezier(0.2, 0.8, 0.2, 1) infinite",
        dash: "dash 1.2s linear infinite",
      },
    },
  },
  plugins: [],
};
