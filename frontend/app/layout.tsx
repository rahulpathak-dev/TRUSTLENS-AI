import type { Metadata, Viewport } from 'next';
import './globals.css';
import './design-system.css';
import PwaClient from './PwaClient';

export const metadata: Metadata = {
  title: 'TRUSTLENS AI — Image intelligence',
  description: 'Privacy-first visual analysis, authorized collection matching, and consent-based public web discovery.',
  appleWebApp: { capable: true, statusBarStyle: 'default', title: 'TrustLens AI' },
  icons: { apple: '/icons/apple-touch-icon.png' },
};
export const viewport: Viewport = { themeColor: '#102a43' };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}<PwaClient /></body></html>;
}
