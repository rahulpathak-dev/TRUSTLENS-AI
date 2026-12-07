'use client';

import { useEffect, useState } from 'react';
import { Download, LockKeyhole, Trash2 } from 'lucide-react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export default function PrivacyCenter({ token, onLogout, onMessage }: { token: string; onLogout: () => void; onMessage: (message: string) => void }) {
  const [retention, setRetention] = useState(30);
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const headers = { Authorization: `Bearer ${token}` };

  useEffect(() => {
    fetch(`${API}/api/v1/privacy/settings`, { headers })
      .then((response) => response.ok ? response.json() : null)
      .then((data) => { if (data) setRetention(data.retention_days); })
      .catch(() => onMessage('Could not load your privacy settings.'));
  }, [token]);

  async function saveRetention() {
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/v1/privacy/settings`, { method: 'PATCH', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ retention_days: retention }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not save retention settings');
      onMessage('Image retention preference saved.');
    } catch (error) { onMessage(error instanceof Error ? error.message : 'Could not save retention settings.'); }
    finally { setBusy(false); }
  }

  async function exportData() {
    const response = await fetch(`${API}/api/v1/privacy/export`, { headers });
    if (!response.ok) { onMessage('Could not export your data.'); return; }
    const blob = new Blob([JSON.stringify(await response.json(), null, 2)], { type: 'application/json' });
    const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = 'trustlens-personal-data.json'; link.click(); URL.revokeObjectURL(link.href);
  }

  async function clearHistory() {
    if (!window.confirm('Delete all search history and query embeddings?')) return;
    const response = await fetch(`${API}/api/v1/privacy/search-history`, { method: 'DELETE', headers });
    onMessage(response.ok ? 'Search history deleted.' : 'Could not delete search history.');
  }

  async function deleteAccount() {
    if (!window.confirm('Permanently delete your account and associated data? This cannot be undone.')) return;
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/v1/privacy/account`, { method: 'DELETE', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ password }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not delete account');
      onLogout();
    } catch (error) { onMessage(error instanceof Error ? error.message : 'Could not delete account.'); }
    finally { setBusy(false); }
  }

  return <>
    <header><p className="text-[10px] font-bold uppercase tracking-[.18em] text-blue-600">PRIVACY CENTER</p><h1 className="mt-2 text-3xl font-bold tracking-tight">Your data, your controls.</h1><p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">Manage retention, export your account data, review public-search consent records, and remove your history or account.</p></header>
    <div className="mt-7 grid max-w-4xl gap-4">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-soft"><div className="flex items-center gap-3"><LockKeyhole className="text-blue-600" size={19}/><div><h2 className="text-sm font-bold">Automatic image deletion</h2><p className="mt-1 text-xs text-slate-500">Uploaded images and associated embeddings expire after the selected period.</p></div></div><div className="mt-5 flex flex-wrap items-center gap-3"><select value={retention} onChange={(event) => setRetention(Number(event.target.value))} className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"><option value={7}>7 days</option><option value={30}>30 days</option><option value={60}>60 days</option><option value={90}>90 days</option><option value={180}>180 days</option><option value={365}>365 days</option></select><button disabled={busy} onClick={saveRetention} className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">Save preference</button></div></section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-soft"><h2 className="text-sm font-bold">Download personal data</h2><p className="mt-1 text-xs text-slate-500">Export account details, analysis history, reports, and notifications as JSON.</p><button onClick={exportData} className="mt-4 inline-flex items-center gap-2 rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold"><Download size={15}/> Download export</button></section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-soft"><h2 className="text-sm font-bold">Delete search history</h2><p className="mt-1 text-xs text-slate-500">Removes saved visual and public-web results, consent records, and query embeddings. Uploaded images remain until separately deleted or expired.</p><button onClick={clearHistory} className="mt-4 inline-flex items-center gap-2 rounded-xl border border-amber-200 px-4 py-2 text-xs font-semibold text-amber-800"><Trash2 size={14}/> Delete search history</button></section>
      <section className="rounded-2xl border border-red-200 bg-red-50/40 p-5"><h2 className="text-sm font-bold text-red-900">Delete account and associated data</h2><p className="mt-1 text-xs leading-5 text-slate-600">Your images, searches, verification requests, reports, and account will be deleted. Enter your password to confirm.</p><div className="mt-4 flex flex-wrap gap-3"><input type="password" value={password} onChange={(event) => setPassword(event.target.value)} minLength={10} autoComplete="current-password" placeholder="Current password" className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"/><button disabled={busy || password.length < 10} onClick={deleteAccount} className="rounded-xl bg-red-700 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">Permanently delete</button></div></section>
    </div>
  </>;
}
