import type { Config } from 'tailwindcss';
const config: Config = { content: ['./app/**/*.{ts,tsx}'], theme: { extend: { colors: { ink: '#17231f', forest: '#174e3d', mint: '#dff3e7', paper: '#f6f8f5' }, boxShadow: { soft: '0 16px 50px rgba(25,54,42,.08)' } } }, plugins: [] };
export default config;
