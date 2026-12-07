'use client';

import { useEffect, useState } from 'react';
import { Camera } from 'lucide-react';

type InstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
};

export default function PwaClient() {
  const [offline, setOffline] = useState(false);
  const [installPrompt, setInstallPrompt] = useState<InstallPromptEvent | null>(null);
  const [iosInstallHint, setIosInstallHint] = useState(false);
  const [offlineSetupFailed, setOfflineSetupFailed] = useState(false);
  const [installError, setInstallError] = useState('');
  const [cameraAvailable, setCameraAvailable] = useState(false);

  useEffect(() => {
    setOffline(!navigator.onLine);
    const handleOnline = () => setOffline(false);
    const handleOffline = () => setOffline(true);
    const handleBeforeInstall = (event: Event) => {
      event.preventDefault();
      setInstallPrompt(event as InstallPromptEvent);
    };
    const handleInstalled = () => {
      setInstallPrompt(null);
      setIosInstallHint(false);
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    window.addEventListener('beforeinstallprompt', handleBeforeInstall);
    window.addEventListener('appinstalled', handleInstalled);

    const updateCameraAvailability = () => {
      setCameraAvailable(Boolean(document.querySelector('input[type="file"][accept*="image/"]')));
    };
    const uploadObserver = new MutationObserver(updateCameraAvailability);
    uploadObserver.observe(document.body, { childList: true, subtree: true });
    updateCameraAvailability();

    const isStandalone = window.matchMedia('(display-mode: standalone)').matches;
    const isAppleMobile = /iphone|ipad|ipod/i.test(navigator.userAgent);
    setIosInstallHint(!isStandalone && isAppleMobile);

    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js')
        .catch(() => setOfflineSetupFailed(true));
    } else {
      setOfflineSetupFailed(true);
    }

    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
      window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
      window.removeEventListener('appinstalled', handleInstalled);
      uploadObserver.disconnect();
    };
  }, []);

  async function installApp() {
    if (!installPrompt) return;
    setInstallError('');
    try {
      await installPrompt.prompt();
      await installPrompt.userChoice;
      setInstallPrompt(null);
    } catch {
      setInstallError('The install prompt could not be opened. Try your browser menu instead.');
    }
  }

  function openCameraPicker() {
    const input = document.querySelector<HTMLInputElement>('input[type="file"][accept*="image/"]');
    if (!input) return;
    const previousCapture = input.getAttribute('capture');
    let restoreTimer: number | undefined;
    input.setAttribute('capture', 'environment');
    const restoreCapture = () => {
      input.removeEventListener('change', restoreCapture);
      if (previousCapture === null) input.removeAttribute('capture');
      else input.setAttribute('capture', previousCapture);
      if (restoreTimer !== undefined) window.clearTimeout(restoreTimer);
    };
    input.addEventListener('change', restoreCapture, { once: true });
    restoreTimer = window.setTimeout(restoreCapture, 30_000);
    input.click();
  }

  return (
    <>
      {offline && (
        <div
          role="alert"
          className="fixed inset-x-0 top-0 z-50 bg-amber-100 px-4 py-3 text-center text-xs font-medium text-amber-950 shadow"
        >
          You are offline. The cached app shell is available; sign-in, uploads, and searches need an internet connection.
        </div>
      )}
      {installPrompt && (
        <button
          type="button"
          onClick={installApp}
          className="fixed bottom-5 right-5 z-40 rounded-xl bg-[#102a43] px-4 py-3 text-sm font-semibold text-white shadow-lg"
        >
          Install TrustLens AI
        </button>
      )}
      {cameraAvailable && !offline && (
        <button
          type="button"
          onClick={openCameraPicker}
          aria-label="Take a photo for image analysis"
          className="fixed bottom-5 left-5 z-40 flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm font-semibold text-slate-800 shadow-lg sm:hidden"
        >
          <Camera size={16} />
          Use camera
        </button>
      )}
      {iosInstallHint && !installPrompt && (
        <div className="fixed bottom-5 right-5 z-40 max-w-xs rounded-xl border border-slate-200 bg-white p-4 text-xs leading-5 text-slate-700 shadow-lg">
          Install TrustLens AI: open your browser’s Share menu and choose “Add to Home Screen”.
          <button
            type="button"
            className="ml-2 font-semibold text-blue-700 underline"
            onClick={() => setIosInstallHint(false)}
          >
            Dismiss
          </button>
        </div>
      )}
      {offlineSetupFailed && (
        <p role="status" className="sr-only">
          Offline support could not be initialized. Searches remain available when connected.
        </p>
      )}
      {installError && (
        <p role="status" className="fixed bottom-20 right-5 z-40 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800 shadow">
          {installError}
        </p>
      )}
    </>
  );
}
