import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'TrustLens AI',
    short_name: 'TrustLens',
    description: 'Privacy-first image analysis and public image footprint search.',
    start_url: '/',
    display: 'standalone',
    background_color: '#f8fafc',
    theme_color: '#102a43',
    orientation: 'any',
    icons: [
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
      { src: '/icons/apple-touch-icon.png', sizes: '180x180', type: 'image/png' },
    ],
  };
}
