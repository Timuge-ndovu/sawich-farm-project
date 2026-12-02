/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        farm: { 50: '#f1f8f1', 100: '#dcefdc', 200: '#b9dfba', 500: '#3f9142', 600: '#2f7a33', 700: '#25622a', 900: '#163a19' },
      },
    },
  },
  plugins: [],
}
