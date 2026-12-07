'use client';

import { useEffect, useState } from 'react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export default function UserManagementPanel({ token }: { token: string }) {
  const [users, setUsers] = useState<any[]>([]);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState<string | null>(null);
  async function load() {
    const response = await fetch(`${API}/api/v1/admin/users`, { headers: { Authorization: `Bearer ${token}` } });
    if (!response.ok) { setError('Administrator access is required to manage users.'); return; }
    setUsers(await response.json());
  }
  useEffect(() => { load().catch(() => setError('Could not load users.')); }, [token]);
  function change(id: string, key: 'role' | 'status', value: string) {
    setUsers((current) => current.map((user) => user.id === id ? { ...user, [key]: value } : user));
  }
  async function save(user: any) {
    setSaving(user.id); setError('');
    try {
      const response = await fetch(`${API}/api/v1/admin/users/${user.id}`, { method: 'PATCH', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ role: user.role, status: user.status }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'User update failed');
      setError(`Updated access for ${user.email}.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'User update failed.'); }
    finally { setSaving(null); }
  }
  return <section className="mt-8"><h2 className="text-sm font-bold">User access management</h2><p className="mt-1 text-xs text-slate-500">Role and account-status changes are written to the audit log. Suspending an account revokes its refresh sessions.</p>{error&&<p role="status" className="mt-3 text-xs text-blue-700">{error}</p>}<div className="mt-3 overflow-x-auto rounded-2xl border border-slate-200 bg-white"><table className="w-full min-w-[640px] text-left text-xs"><thead className="bg-slate-50 text-slate-500"><tr><th className="p-4">Account</th><th className="p-4">Role</th><th className="p-4">Status</th><th className="p-4">Action</th></tr></thead><tbody>{users.map((user) => <tr key={user.id} className="border-t border-slate-100"><td className="p-4 font-medium">{user.email}</td><td className="p-4"><select aria-label={`Role for ${user.email}`} value={user.role} onChange={(event) => change(user.id, 'role', event.target.value)} className="rounded-lg border border-slate-200 p-2"><option value="user">User</option><option value="moderator">Moderator</option><option value="admin">Administrator</option></select></td><td className="p-4"><select aria-label={`Status for ${user.email}`} value={user.status} onChange={(event) => change(user.id, 'status', event.target.value)} className="rounded-lg border border-slate-200 p-2"><option value="active">Active</option><option value="suspended">Suspended</option></select></td><td className="p-4"><button disabled={saving === user.id} onClick={() => save(user)} className="rounded-lg bg-blue-600 px-3 py-2 font-semibold text-white disabled:opacity-50">{saving === user.id ? 'Saving…' : 'Save'}</button></td></tr>)}</tbody></table>{!users.length && !error && <p className="p-5 text-xs text-slate-500">No users available.</p>}</div></section>;
}
