'use client';

import { useCallback, useEffect, useState } from 'react';
import { Bell, Check } from 'lucide-react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export default function NotificationPanel({ token }: { token: string }) {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    try {
      const response = await fetch(`${API}/api/v1/notifications`, { headers: { Authorization: `Bearer ${token}` } });
      if (response.ok) setItems((await response.json()).items);
    } finally { setLoading(false); }
  }, [token]);
  useEffect(() => { load(); }, [load]);
  async function markRead(id: string) {
    const response = await fetch(`${API}/api/v1/notifications/${id}/read`, { method: 'PATCH', headers: { Authorization: `Bearer ${token}` } });
    if (response.ok) setItems((current) => current.map((item) => item.id === id ? { ...item, is_read: true } : item));
  }
  return <><header><p className="text-[10px] font-bold uppercase tracking-[.18em] text-blue-600">ACCOUNT ACTIVITY</p><h1 className="mt-2 text-3xl font-bold tracking-tight">Notifications</h1><p className="mt-2 text-sm text-slate-500">Updates from image analysis, search, reports, and voluntary review.</p></header><section className="mt-7 max-w-3xl space-y-3">{loading ? <div className="rounded-2xl bg-white p-6 text-sm text-slate-500">Loading notifications…</div> : items.map((item) => <article key={item.id} className={`flex items-start gap-4 rounded-2xl border bg-white p-5 ${item.is_read ? 'border-slate-200' : 'border-blue-200 shadow-soft'}`}><span className="mt-0.5 rounded-xl bg-blue-50 p-2 text-blue-700"><Bell size={16}/></span><div className="min-w-0 flex-1"><h2 className="text-sm font-semibold">{item.title}</h2><p className="mt-1 text-xs leading-5 text-slate-500">{item.message}</p><time className="mt-2 block text-[10px] text-slate-400">{new Date(item.created_at).toLocaleString()}</time></div>{!item.is_read && <button aria-label="Mark notification as read" onClick={() => markRead(item.id)} className="rounded-lg border border-slate-200 p-2 text-slate-500 hover:text-blue-700"><Check size={15}/></button>}</article>)}{!loading && !items.length && <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">No notifications yet.</div>}</section></>;
}
