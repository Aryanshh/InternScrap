import React, { useEffect, useRef } from 'react';
import {
  Search,
  X,
  GraduationCap,
  Building2,
  MapPin,
  LocateFixed,
  RefreshCw,
} from 'lucide-react';
import { FilterState } from '../types/job';

interface FilterBarProps {
  filters: FilterState;
  categories: string[];
  sources: string[];
  hasActiveResume: boolean;
  isDiscoveringNearMe?: boolean;
  onFilterChange: (updates: Partial<FilterState>) => void;
  onDiscoverNearMe?: (useGps: boolean) => void;
  onReset: () => void;
}

export const FilterBar: React.FC<FilterBarProps> = ({
  filters,
  categories,
  sources,
  hasActiveResume,
  isDiscoveringNearMe = false,
  onFilterChange,
  onDiscoverNearMe,
  onReset,
}) => {
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const remoteTypes = [
    { label: 'All', value: 'all' },
    { label: 'Remote', value: 'remote' },
    { label: 'Hybrid', value: 'hybrid' },
    { label: 'On-site', value: 'on-site' },
  ];

  const hasActiveFilters =
    filters.search !== '' ||
    filters.company !== '' ||
    filters.remote_type !== 'all' ||
    filters.category !== 'all' ||
    filters.source !== 'all' ||
    filters.is_internship === true ||
    Boolean(filters.near_me_only) ||
    (filters.min_match_score !== undefined && filters.min_match_score > 0);

  return (
    <div className="bg-white rounded-3xl border border-[#d4dcf0] p-5 sm:p-6 mb-6 space-y-4">
      {/* Row 1: Smart Search Input, Dedicated Company Filter, Internship & Reset */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-stretch lg:items-center">
        {/* Smart Tokenized Search Box */}
        <div className="relative lg:col-span-5">
          <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
            <Search className="w-4 h-4" />
          </div>
          <input
            ref={searchInputRef}
            type="text"
            value={filters.search}
            onChange={(e) => onFilterChange({ search: e.target.value, page: 1 })}
            placeholder="Smart search roles & skills (Ctrl+K, e.g. remote ai intern)..."
            className="w-full pl-10 pr-10 py-2.5 bg-[#f6f8fe] border border-[#d4dcf0] rounded-full text-sm focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] focus:bg-white transition-all text-[#0f172a] placeholder-slate-400 font-normal"
          />
          {filters.search && (
            <button
              type="button"
              onClick={() => onFilterChange({ search: '', page: 1 })}
              className="absolute inset-y-0 right-0 pr-3.5 flex items-center text-slate-400 hover:text-slate-600 transition-colors cursor-pointer"
              aria-label="Clear search"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Dedicated Company Name Filter */}
        <div className="relative lg:col-span-4">
          <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-[#4338ca]">
            <Building2 className="w-4 h-4" />
          </div>
          <input
            type="text"
            value={filters.company}
            onChange={(e) => onFilterChange({ company: e.target.value, page: 1 })}
            placeholder="Filter by company name (e.g. Sarvam AI, Mercor)..."
            className="w-full pl-10 pr-9 py-2.5 bg-[#f6f8fe] border border-[#d4dcf0] rounded-full text-sm focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] focus:bg-white transition-all text-[#0f172a] placeholder-slate-400 font-normal"
          />
          {filters.company && (
            <button
              type="button"
              onClick={() => onFilterChange({ company: '', page: 1 })}
              className="absolute inset-y-0 right-0 pr-3.5 flex items-center text-slate-400 hover:text-slate-600 transition-colors cursor-pointer"
              aria-label="Clear company filter"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Internship Toggle & Reset */}
        <div className="flex items-center gap-2 lg:col-span-3 lg:justify-end">
          <button
            type="button"
            onClick={() =>
              onFilterChange({
                is_internship: filters.is_internship ? null : true,
                page: 1,
              })
            }
            className={`interactive-button inline-flex items-center px-3.5 py-2.5 rounded-full text-xs sm:text-sm font-medium transition-all cursor-pointer ${
              filters.is_internship
                ? 'bg-[#1e1b4b] text-[#f6f8fe] ring-2 ring-[#4338ca]/30'
                : 'bg-[#f6f8fe] text-[#0f172a] hover:border-[#4338ca] border border-[#d4dcf0]'
            }`}
          >
            <GraduationCap className="w-4 h-4 mr-1.5 text-amber-600" />
            <span>Internships</span>
          </button>

          {hasActiveFilters && (
            <button
              type="button"
              onClick={onReset}
              className="interactive-button inline-flex items-center px-3.5 py-2.5 rounded-full text-xs sm:text-sm font-medium text-slate-600 hover:text-[#0f172a] hover:border-[#4f46e5] border border-[#d4dcf0] transition-colors cursor-pointer"
              title="Reset all filters"
            >
              <X className="w-3.5 h-3.5 mr-1" />
              Reset
            </button>
          )}
        </div>
      </div>

      {/* Row 2: Near Me Location & Live Local/Remote Discovery Bar */}
      <div className="flex flex-col md:flex-row items-stretch md:items-center gap-2.5 p-3 rounded-2xl bg-[#f6f8fe] border border-[#d4dcf0]">
        <div className="relative flex-1 min-w-0">
          <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-emerald-700">
            <MapPin className="w-4 h-4" />
          </div>
          <input
            type="text"
            value={filters.near}
            onChange={(e) => onFilterChange({ near: e.target.value, page: 1 })}
            placeholder="Your city/region for local & remote prioritization (e.g. Bengaluru, Delhi, Austin)..."
            className="w-full pl-9 pr-8 py-2 bg-white border border-[#d4dcf0] rounded-full text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] text-[#0f172a] placeholder-slate-400"
          />
          {filters.near && (
            <button
              type="button"
              onClick={() =>
                onFilterChange({
                  near: '',
                  user_lat: undefined,
                  user_lon: undefined,
                  page: 1,
                })
              }
              className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 cursor-pointer"
              aria-label="Clear location"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() =>
              onFilterChange({
                near_me_only: !filters.near_me_only,
                page: 1,
              })
            }
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-xs font-medium transition-all cursor-pointer border ${
              filters.near_me_only
                ? 'bg-emerald-700 text-white border-emerald-700'
                : 'bg-white text-slate-700 border-[#d4dcf0] hover:border-[#4338ca]'
            }`}
            title="Show local jobs near you plus Worldwide/Regional remote jobs only"
          >
            <MapPin className="w-3.5 h-3.5" />
            <span>Near Me + Accessible Remote</span>
          </button>

          {onDiscoverNearMe && (
            <>
              <button
                type="button"
                disabled={isDiscoveringNearMe}
                onClick={() => onDiscoverNearMe(true)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-white hover:border-[#4338ca] text-[#0f172a] border border-[#d4dcf0] text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
                title="Use live browser GPS coordinates to find nearby startups and local openings"
              >
                <LocateFixed className="w-3.5 h-3.5 text-[#4338ca]" />
                <span>Use My GPS</span>
              </button>

              <button
                type="button"
                disabled={isDiscoveringNearMe}
                onClick={() => onDiscoverNearMe(false)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isDiscoveringNearMe ? 'animate-spin' : ''}`} />
                <span>{isDiscoveringNearMe ? 'Scanning...' : 'Fetch Live Local & Remote'}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {/* Row 3: Quick Platform & Local Chips */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 text-xs scrollbar-none">
        <span className="text-slate-500 font-mono font-medium uppercase tracking-[0.25em] text-[10px] shrink-0 mr-1.5 select-none">
          Feed:
        </span>
        {[
          { label: 'All Feeds', value: 'all' },
          { label: 'Local Near You', value: 'nearby_local' },
          { label: 'Himalayas', value: 'himalayas' },
          { label: 'Jobicy', value: 'jobicy' },
          { label: 'WeWorkRemotely', value: 'weworkremotely' },
          { label: 'Remotive', value: 'remotive' },
          { label: 'RemoteOK', value: 'remoteok' },
          { label: 'Wellfound', value: 'wellfound' },
          { label: 'Outlier AI', value: 'outlier' },
          { label: 'Mercor', value: 'mercor' },
          { label: 'Threads', value: 'threads' },
        ].map((p) => {
          const active = filters.source.toLowerCase() === p.value.toLowerCase();
          return (
            <button
              key={p.value}
              type="button"
              onClick={() => onFilterChange({ source: p.value, page: 1 })}
              className={`interactive-button px-3 py-1 rounded-full font-mono text-[10px] uppercase tracking-[0.15em] transition-all shrink-0 cursor-pointer ${
                active
                  ? 'bg-[#1e1b4b] text-[#f6f8fe] font-medium'
                  : 'bg-[#f6f8fe] hover:border-[#4338ca] text-slate-600 font-medium border border-[#d4dcf0]'
              }`}
            >
              {p.label}
            </button>
          );
        })}
      </div>

      {/* Row 4: Structured Filter Controls */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 pt-4 border-t border-[#d4dcf0]">
        {/* Work Mode Pills */}
        <div>
          <label className="block text-[10px] font-mono font-medium text-slate-500 uppercase tracking-[0.25em] mb-1.5">
            Work Mode
          </label>
          <div className="flex bg-[#e8eefc] p-1 rounded-full border border-[#d4dcf0]">
            {remoteTypes.map((t) => {
              const active = filters.remote_type === t.value;
              return (
                <button
                  key={t.value}
                  type="button"
                  onClick={() => onFilterChange({ remote_type: t.value, page: 1 })}
                  className={`interactive-button flex-1 text-xs py-1.5 font-medium rounded-full transition-all cursor-pointer ${
                    active
                      ? 'bg-[#1e1b4b] text-[#f6f8fe] font-medium'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  {t.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Category Dropdown */}
        <div>
          <label className="block text-[10px] font-mono font-medium text-slate-500 uppercase tracking-[0.25em] mb-1.5">
            Category
          </label>
          <select
            value={filters.category}
            onChange={(e) => onFilterChange({ category: e.target.value, page: 1 })}
            className="w-full py-2 px-3.5 bg-[#f6f8fe] border border-[#d4dcf0] rounded-full text-xs sm:text-sm text-[#0f172a] font-medium focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] focus:bg-white transition-colors cursor-pointer"
          >
            <option value="all">All Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>

        {/* Source Dropdown */}
        <div>
          <label className="block text-[10px] font-mono font-medium text-slate-500 uppercase tracking-[0.25em] mb-1.5">
            Source Platform
          </label>
          <select
            value={filters.source}
            onChange={(e) => onFilterChange({ source: e.target.value, page: 1 })}
            className="w-full py-2 px-3.5 bg-[#f6f8fe] border border-[#d4dcf0] rounded-full text-xs sm:text-sm text-[#0f172a] font-medium focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] focus:bg-white transition-colors cursor-pointer"
          >
            <option value="all">All Sources</option>
            {Array.from(
              new Set([
                ...sources,
                'nearby_local',
                'himalayas',
                'jobicy',
                'weworkremotely',
                'remotive',
                'remoteok',
                'outlier',
                'mercor',
                'wellfound',
                'alignerr',
                'mindrift',
              ])
            ).map((s) => (
              <option key={s} value={s}>
                {s.toUpperCase()}
              </option>
            ))}
          </select>
        </div>

        {/* Match Score Threshold Filter */}
        <div>
          <label className="block text-[10px] font-mono font-medium text-slate-500 uppercase tracking-[0.25em] mb-1.5">
            Match Score
          </label>
          <select
            disabled={!hasActiveResume}
            value={filters.min_match_score || 'all'}
            onChange={(e) =>
              onFilterChange({
                min_match_score: e.target.value === 'all' ? undefined : Number(e.target.value),
                page: 1,
              })
            }
            className="w-full py-2 px-3.5 bg-[#f6f8fe] border border-[#d4dcf0] rounded-full text-xs sm:text-sm text-[#0f172a] font-medium focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] focus:bg-white transition-colors cursor-pointer disabled:opacity-50"
          >
            <option value="all">{hasActiveResume ? 'All Scores' : 'Upload Resume First'}</option>
            <option value="70">High Match (70%+)</option>
            <option value="50">Moderate Match (50%+)</option>
            <option value="30">Any Relevance (30%+)</option>
          </select>
        </div>

        {/* Sort Selector */}
        <div>
          <label className="block text-[10px] font-mono font-medium text-slate-500 uppercase tracking-[0.25em] mb-1.5">
            Sort Order
          </label>
          <select
            value={filters.sort_by}
            onChange={(e) => onFilterChange({ sort_by: e.target.value, page: 1 })}
            className="w-full py-2 px-3.5 bg-[#f6f8fe] border border-[#d4dcf0] rounded-full text-xs sm:text-sm text-[#0f172a] font-medium focus:outline-none focus:ring-2 focus:ring-[#4338ca]/20 focus:border-[#4338ca] focus:bg-white transition-colors cursor-pointer"
          >
            <option value="relevance_desc">Best Relevance (Remote + Near Me)</option>
            <option value="distance_asc">Nearest to Me (Distance)</option>
            {hasActiveResume && <option value="match_score_desc">Resume Match (Highest)</option>}
            <option value="posted_date_desc">Newest First</option>
            <option value="posted_date_asc">Oldest First</option>
            <option value="title_asc">Role Title (A-Z)</option>
          </select>
        </div>
      </div>
    </div>
  );
};
