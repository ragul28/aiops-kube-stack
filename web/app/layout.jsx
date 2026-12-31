import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import './globals.css';

const FAVICON =
  "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none'%3E%3Crect x='2' y='2' width='20' height='20' rx='5' fill='%23111111'/%3E%3Cpath d='M7.25 14.5L10.5 11.25L13 13.75L16.75 9.5' stroke='%23FFFFFF' stroke-width='1.9' stroke-linecap='square' stroke-linejoin='miter'/%3E%3Crect x='15.25' y='7.75' width='2.5' height='2.5' fill='%23FFFFFF'/%3E%3Crect x='6.25' y='14.75' width='2.25' height='2.25' fill='%23FFFFFF'/%3E%3C/svg%3E";

export const metadata = {
  title: 'SentinelOps — Operations Console',
  description: 'Simulated incident telemetry and investigation console for SentinelOps.',
  icons: { icon: FAVICON },
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
