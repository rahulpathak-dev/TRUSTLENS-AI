'use client';

import { useEffect, useMemo, useState } from 'react';
import { Download, ExternalLink, Search, ShieldCheck } from 'lucide-react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

type SearchItem = {
  id: string;
  source_type: 'authorized_collection' | 'public_web';
  platform: string;
  provider: string;
  publisher_name: string | null;
  title: string | null;
  source_url: string | null;
  original_source_url: string | null;
  thumbnail: string | null;
  similarity_score: number | null;
  score_kind: string;
  match_category: string;
  match_method: string;
  evidence: Record<string, unknown>;
  verification_status: string;
  discovered_at: string | null;
};

type SavedItem = {
  id: string;
  result_key: string;
  saved_at: string;
  result: SearchItem;
};

type CoverageProvider = {
  id: string;
  category: string;
  status: string;
  message?: string | null;
  searched: boolean;
  attempted: boolean;
};

type Coverage = {
  search_status: string;
  providers: CoverageProvider[];
  authorized_collection_search: {
    status: string;
    searched: boolean;
    method: string;
  };
  limitations: string[];
};

const categories: Record<string, string> = {
  exact_or_near_exact: 'Exact or near-exact visual evidence',
  high_visual_similarity: 'High visual similarity',
  partial_or_cropped_match: 'Partial or cropped match',
  possible_related_image: 'Possible related image',
  text_only_or_keyword_related: 'Text or keyword match',
};

function providerLabel(id: string) {
  return id === 'google_cloud_vision_web_detection'
    ? 'Google Cloud Vision Web Detection'
    : id.replaceAll('_', ' ');
}

function statusLabel(status: string) {
  return status.replaceAll('_', ' ');
}

function dimensionsLabel(value: unknown) {
  if (
    typeof value !== 'object' || value === null
    || !('width' in value) || !('height' in value)
    || typeof value.width !== 'number' || typeof value.height !== 'number'
  ) return null;
  return `${value.width} × ${value.height}`;
}

export default function PublicFootprintSearch({
  searchId,
  token,
}: {
  searchId?: string;
  token: string;
}) {
  const [providers, setProviders] = useState<CoverageProvider[]>([]);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [items, setItems] = useState<SearchItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [providerLoading, setProviderLoading] = useState(true);
  const [providerStatusFailed, setProviderStatusFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [saved, setSaved] = useState<Record<string, boolean>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [savedItems, setSavedItems] = useState<SavedItem[]>([]);
  const [showSaved, setShowSaved] = useState(false);
  const [savedLoading, setSavedLoading] = useState(false);

  const [source, setSource] = useState('all');
  const [category, setCategory] = useState('all');
  const [platform, setPlatform] = useState('');
  const [discoveredFrom, setDiscoveredFrom] = useState('');
  const [discoveredTo, setDiscoveredTo] = useState('');
  const [scoreMin, setScoreMin] = useState('');
  const [scoreMax, setScoreMax] = useState('');
  const [sort, setSort] = useState('highest_similarity');

  const webProvider = providers.find((provider) => provider.id === 'google_cloud_vision_web_detection');
  const successfulSources = useMemo(
    () => (coverage?.providers || []).filter((provider) => provider.searched),
    [coverage],
  );
  const anySourceSearched = Boolean(
    coverage?.authorized_collection_search.searched || successfulSources.length,
  );

  useEffect(() => {
    let active = true;
    fetch(`${API}/api/v1/search/providers`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error('Provider status is unavailable.');
        return response.json();
      })
      .then((data) => {
        if (active) {
          setProviders(data.providers || []);
          setProviderStatusFailed(false);
        }
      })
      .catch((reason) => {
        if (active) {
          setProviderStatusFailed(true);
          setError(reason instanceof Error ? reason.message : 'Provider status is unavailable.');
        }
      })
      .finally(() => {
        if (active) setProviderLoading(false);
      });
    return () => { active = false; };
  }, [token]);

  useEffect(() => {
    setConsent(false);
    setSaved({});
  }, [searchId]);

  useEffect(() => {
    if (!searchId) {
      setItems([]);
      setCoverage(null);
      return;
    }
    let active = true;
    const controller = new AbortController();
    const query = new URLSearchParams({ source, sort });
    if (category !== 'all') query.set('match_category', category);
    if (platform.trim()) query.set('platform', platform.trim());
    if (discoveredFrom) query.set('discovered_from', discoveredFrom);
    if (discoveredTo) query.set('discovered_to', discoveredTo);
    if (scoreMin !== '') query.set('score_min', scoreMin);
    if (scoreMax !== '') query.set('score_max', scoreMax);

    setLoading(true);
    setError('');
    Promise.all([
      fetch(`${API}/api/v1/search/${searchId}/results?${query}`, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      }),
      fetch(`${API}/api/v1/search/${searchId}/coverage`, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      }),
    ])
      .then(async ([resultsResponse, coverageResponse]) => {
        const [resultsData, coverageData] = await Promise.all([
          resultsResponse.json(),
          coverageResponse.json(),
        ]);
        if (!resultsResponse.ok) throw new Error(resultsData.detail || 'Search results could not be loaded.');
        if (!coverageResponse.ok) throw new Error(coverageData.detail || 'Search coverage could not be loaded.');
        return [resultsData, coverageData] as const;
      })
      .then(([resultsData, coverageData]) => {
        if (!active) return;
        setItems(resultsData.items || []);
        setCoverage(coverageData);
      })
      .catch((reason) => {
        if (active && reason?.name !== 'AbortError') {
          setError(reason instanceof Error ? reason.message : 'Search data could not be loaded.');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [
    searchId, token, source, category, platform, discoveredFrom, discoveredTo,
    scoreMin, scoreMax, sort, refreshVersion,
  ]);

  async function searchPublicWeb() {
    if (!searchId || !consent || busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(`${API}/api/v1/search/${searchId}/public-web`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ consent: true }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Public web search failed.');
      setNotice(data.status === 'complete'
        ? `${data.items?.length || 0} provider-reported public page${data.items?.length === 1 ? '' : 's'} returned.`
        : data.message || 'Public web search could not be completed.');
      setRefreshVersion((value) => value + 1);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Public web search failed.');
    } finally {
      setBusy(false);
    }
  }

  async function saveResult(item: SearchItem) {
    if (!searchId || saving) return;
    setSaving(item.id);
    setError('');
    try {
      const response = await fetch(`${API}/api/v1/results/${encodeURIComponent(item.id)}/save`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ search_id: searchId }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'This result could not be saved.');
      setSaved((current) => ({ ...current, [item.id]: true }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'This result could not be saved.');
    } finally {
      setSaving(null);
    }
  }

  async function exportCsv() {
    if (!searchId || exporting) return;
    setExporting(true);
    setError('');
    try {
      const response = await fetch(
        `${API}/api/v1/search/${encodeURIComponent(searchId)}/results.csv`,
        { headers: { Authorization: `Bearer ${token}` } },
      );
      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.detail || 'Search results could not be exported.');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `trustlens-search-${searchId}.csv`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Search results could not be exported.');
    } finally {
      setExporting(false);
    }
  }

  async function toggleSavedResults() {
    if (showSaved) {
      setShowSaved(false);
      return;
    }
    setShowSaved(true);
    setSavedLoading(true);
    setError('');
    try {
      const response = await fetch(`${API}/api/v1/results/saved`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Saved results could not be loaded.');
      setSavedItems(data.items || []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Saved results could not be loaded.');
    } finally {
      setSavedLoading(false);
    }
  }

  async function removeSavedResult(item: SavedItem) {
    setError('');
    try {
      const response = await fetch(`${API}/api/v1/results/saved/${encodeURIComponent(item.id)}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Saved result could not be deleted.');
      setSavedItems((current) => current.filter((savedItem) => savedItem.id !== item.id));
      setSaved((current) => ({ ...current, [item.result_key]: false }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Saved result could not be deleted.');
    }
  }

  return (
    <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-soft">
      <div className="flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-blue-50 text-blue-700">
          <Search size={17} />
        </span>
        <div>
          <h2 className="text-sm font-bold">Search results and public image footprint</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            Compare against authorized collections and, only with separate consent, search the
            public web. Scores are review signals, not probabilities or proof of ownership.
          </p>
        </div>
      </div>

      <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-bold">Search coverage</h3>
          <span className="text-[10px] capitalize text-slate-500">
            Search status: {coverage?.search_status || 'loading'}
          </span>
        </div>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          <CoverageStatus
            label="Authorized collection"
            status={coverage?.authorized_collection_search.status || 'loading'}
            searched={Boolean(coverage?.authorized_collection_search.searched)}
          />
          {coverage?.providers.map((provider) => (
            <CoverageStatus
              key={provider.id}
              label={providerLabel(provider.id)}
              status={provider.status}
              searched={provider.searched}
              message={provider.message}
            />
          ))}
        </div>
        {coverage?.limitations.map((limitation) => (
          <p key={limitation} className="mt-2 text-[10px] leading-4 text-slate-500">{limitation}</p>
        ))}
      </div>

      {providerLoading ? (
        <p className="mt-4 text-xs text-slate-500">Checking configured public search providers…</p>
      ) : webProvider?.status === 'enabled' ? (
        <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/60 p-4">
          <label className="flex items-start gap-2 text-xs leading-5 text-slate-700">
            <input
              type="checkbox"
              checked={consent}
              onChange={(event) => setConsent(event.target.checked)}
              className="mt-1 accent-blue-600"
            />
            I authorize sending this image to Google Cloud Vision Web Detection for public web
            search. The provider will receive the image, and its terms and retention policy apply.
          </label>
          <button
            type="button"
            disabled={!searchId || !consent || busy}
            onClick={searchPublicWeb}
            className="mt-3 inline-flex items-center gap-2 rounded-lg bg-[#1d4ed8] px-4 py-2.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Search size={14} />
            {busy ? 'Searching public web…' : 'Search public web'}
          </button>
        </div>
      ) : (
        <p className="mt-4 rounded-xl bg-slate-50 p-4 text-xs leading-5 text-slate-500">
          {providerStatusFailed
            ? 'Provider status is unavailable. No external provider has been searched.'
            : webProvider?.message || 'Public web search is not configured. No external provider has been searched.'}
        </p>
      )}

      {notice && <p role="status" className="mt-3 text-xs text-emerald-700">{notice}</p>}
      {error && <p role="alert" className="mt-3 text-xs text-red-600">{error}</p>}

      <div className="mt-5">
        <h3 className="text-xs font-bold">Filter and rank results</h3>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-[10px] font-semibold text-slate-600">
            Source
            <select value={source} onChange={(event) => setSource(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs">
              <option value="all">All sources</option>
              <option value="authorized_collection">Authorized collection</option>
              <option value="public_web">Public web</option>
            </select>
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Match category
            <select value={category} onChange={(event) => setCategory(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs">
              <option value="all">All categories</option>
              {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Platform/source
            <input value={platform} onChange={(event) => setPlatform(event.target.value)} placeholder="Filter by source name" className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs" />
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Sort
            <select value={sort} onChange={(event) => setSort(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs">
              <option value="highest_similarity">Highest similarity</option>
              <option value="newest">Newest discovered</option>
              <option value="source">Source/platform</option>
            </select>
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Discovered from
            <input type="date" value={discoveredFrom} onChange={(event) => setDiscoveredFrom(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs" />
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Discovered to
            <input type="date" value={discoveredTo} onChange={(event) => setDiscoveredTo(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs" />
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Minimum score (0-100)
            <input type="number" min="0" max="100" value={scoreMin} onChange={(event) => setScoreMin(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs" />
          </label>
          <label className="text-[10px] font-semibold text-slate-600">
            Maximum score (0-100)
            <input type="number" min="0" max="100" value={scoreMax} onChange={(event) => setScoreMax(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2 text-xs" />
          </label>
        </div>
      </div>

      <div className="mt-5">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-xs font-bold">Results</h3>
          <div className="flex items-center gap-3">
            {searchId && (
              <button
                type="button"
                onClick={exportCsv}
                disabled={exporting}
                className="flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline disabled:opacity-50"
              >
                <Download size={12} />
                {exporting ? 'Exporting…' : 'Export CSV'}
              </button>
            )}
            <button type="button" onClick={toggleSavedResults} className="text-[10px] font-semibold text-blue-700 hover:underline">
              {showSaved ? 'Hide saved results' : 'Saved results'}
            </button>
            <span className="text-[10px] text-slate-500">{loading ? 'Updating…' : `${items.length} shown`}</span>
          </div>
        </div>
        {loading && items.length === 0 ? (
          <p className="mt-3 rounded-xl bg-slate-50 p-4 text-xs text-slate-500">Loading search results…</p>
        ) : items.length === 0 ? (
          <p className="mt-3 rounded-xl border border-dashed border-slate-200 p-5 text-center text-xs leading-5 text-slate-500">
            {anySourceSearched
              ? 'No matches were found in the sources that were successfully searched.'
              : 'No results are available yet. Sources that were not searched are listed in the coverage panel.'}
          </p>
        ) : (
          <div className="mt-3 space-y-3">
            {items.map((item) => (
              <article key={`${item.source_type}-${item.id}`} className="grid gap-3 rounded-xl border border-slate-200 p-3 sm:grid-cols-[112px_1fr]">
                <div className="grid min-h-[96px] place-items-center overflow-hidden rounded-lg bg-slate-100">
                  {item.thumbnail
                    ? <img src={item.thumbnail} alt="Authorized collection image result" className="h-full max-h-36 w-full object-cover" />
                    : <span className="px-2 text-center text-[10px] text-slate-400">No permitted thumbnail</span>}
                </div>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <span className="rounded-full bg-blue-50 px-2 py-1 text-[9px] font-semibold text-blue-700">
                      {categories[item.match_category] || statusLabel(item.match_category)}
                    </span>
                    <button
                      type="button"
                      disabled={saving === item.id || saved[item.id] || !searchId}
                      onClick={() => saveResult(item)}
                      className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50"
                    >
                      {saved[item.id] ? 'Saved' : saving === item.id ? 'Saving…' : 'Save result'}
                    </button>
                  </div>
                  <p className="mt-2 text-[10px] font-semibold text-slate-500">
                    {item.platform} · {providerLabel(item.provider)}
                  </p>
                  {item.publisher_name && <p className="mt-1 text-xs text-slate-700">{item.publisher_name}</p>}
                  <p className="mt-1 break-words text-xs font-semibold text-slate-800">{item.title || 'Untitled source'}</p>
                  {item.similarity_score === null ? (
                    <p className="mt-2 text-[10px] text-slate-500">No independent similarity score was computed; showing provider-reported evidence only.</p>
                  ) : (
                    <p className="mt-2 text-[10px] font-semibold text-slate-700">
                      {item.score_kind === 'heuristic_visual_score' ? 'Heuristic visual review score' : 'Normalized cosine scale'}: {item.similarity_score}/100
                      {' '}<span className="font-normal">(not a probability)</span>
                    </p>
                  )}
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">{item.match_method}</p>
                  {item.source_url && (
                    <a href={item.source_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex items-center gap-1 break-all text-[10px] font-semibold text-blue-700 hover:underline">
                      Open source page <ExternalLink size={11} />
                    </a>
                  )}
                  {item.original_source_url && item.original_source_url !== item.source_url && (
                    <a href={item.original_source_url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-1 break-all text-[10px] text-slate-500 hover:text-blue-700">
                      Provider-reported image URL <ExternalLink size={10} />
                    </a>
                  )}
                  {item.discovered_at && <p className="mt-1 text-[10px] text-slate-400">Discovered {new Date(item.discovered_at).toLocaleString()}</p>}
                  <p className="mt-1 text-[10px] text-slate-500">Verification: {statusLabel(item.verification_status)}</p>
                  {item.evidence.openclip_cosine !== undefined && (
                    <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-500">
                      <span>OpenCLIP cosine: {String(item.evidence.openclip_cosine)}</span>
                      {item.evidence.perceptual_hash_hamming_distance !== undefined && <span>pHash Hamming distance: {String(item.evidence.perceptual_hash_hamming_distance)}</span>}
                      {item.evidence.crop_tolerant_hash_hamming_distance !== undefined && <span>Crop-tolerant pHash distance: {String(item.evidence.crop_tolerant_hash_hamming_distance)}</span>}
                      {item.evidence.aspect_ratio_similarity !== undefined && <span>Aspect-ratio similarity: {String(item.evidence.aspect_ratio_similarity)}</span>}
                      {dimensionsLabel(item.evidence.query_dimensions) && <span>Query dimensions: {dimensionsLabel(item.evidence.query_dimensions)}</span>}
                      {dimensionsLabel(item.evidence.candidate_dimensions) && <span>Candidate dimensions: {dimensionsLabel(item.evidence.candidate_dimensions)}</span>}
                      {typeof item.evidence.ocr_overlap === 'object' && item.evidence.ocr_overlap !== null && 'status' in item.evidence.ocr_overlap && <span>OCR overlap: {statusLabel(String(item.evidence.ocr_overlap.status || 'not computed'))}</span>}
                    </div>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      {showSaved && (
        <div className="mt-5 rounded-xl border border-slate-200 p-4">
          <h3 className="text-xs font-bold">Saved result snapshots</h3>
          {savedLoading ? (
            <p className="mt-2 text-[10px] text-slate-500">Loading saved results…</p>
          ) : savedItems.length === 0 ? (
            <p className="mt-2 text-[10px] text-slate-500">No results have been saved.</p>
          ) : (
            <div className="mt-2 space-y-2">
              {savedItems.map((item) => (
                <article key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 p-3">
                  <div className="min-w-0">
                    <p className="text-[10px] font-semibold text-slate-700">{item.result.title || item.result.platform}</p>
                    <p className="text-[9px] text-slate-500">{item.result.platform} · Saved {new Date(item.saved_at).toLocaleString()}</p>
                    {item.result.source_url && <a href={item.result.source_url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-1 break-all text-[9px] text-blue-700">Open saved source <ExternalLink size={10} /></a>}
                  </div>
                  <button type="button" onClick={() => removeSavedResult(item)} className="text-[10px] font-semibold text-red-600">Remove</button>
                </article>
              ))}
            </div>
          )}
        </div>
      )}

      <p className="mt-4 flex items-start gap-2 text-[10px] leading-4 text-slate-500">
        <ShieldCheck size={13} className="mt-0.5 shrink-0" />
        Search results are leads for human review, not proof of identity, ownership, authenticity, or provenance.
      </p>
    </section>
  );
}

function CoverageStatus({
  label,
  status,
  searched,
  message,
}: {
  label: string;
  status: string;
  searched: boolean;
  message?: string | null;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <p className="text-[10px] font-semibold text-slate-700">{label}</p>
      <p className={`mt-1 text-[10px] capitalize ${searched ? 'text-emerald-700' : 'text-slate-500'}`}>
        {searched ? 'Successfully searched' : statusLabel(status)}
      </p>
      {message && <p className="mt-1 text-[9px] leading-4 text-slate-400">{message}</p>}
    </div>
  );
}
