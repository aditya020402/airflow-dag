/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eff6ff',
          500: '#3b82f6',
          600: '#2563eb',
          700: '#1d4ed8',
          900: '#1e3a8a',
        },
        // Semantic surface tokens — values switch automatically via CSS variables
        canvas:       'rgb(var(--canvas)     / <alpha-value>)',
        surface:      'rgb(var(--surface)    / <alpha-value>)',
        elevated:     'rgb(var(--elevated)   / <alpha-value>)',
        'dim-border': 'rgb(var(--dim-border) / <alpha-value>)',
      },
      textColor: {
        main:  'rgb(var(--text-main)  / <alpha-value>)',
        dim:   'rgb(var(--text-dim)   / <alpha-value>)',
        faint: 'rgb(var(--text-faint) / <alpha-value>)',
      },
      borderColor: {
        dim: 'rgb(var(--dim-border) / <alpha-value>)',
      },
    },
  },
  plugins: [],
}
