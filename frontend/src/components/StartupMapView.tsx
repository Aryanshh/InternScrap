import React, { useCallback, useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import {
  Check,
  CheckCircle2,
  Compass,
  Copy,
  Crosshair,
  ExternalLink,
  FileText,
  Globe,
  Linkedin,
  Loader2,
  Mail,
  MapPin,
  Navigation,
  Paperclip,
  Phone,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
  Upload,
  X,
} from 'lucide-react';
import {
  HRSector,
  HRSettingsData,
  NearbyEmailPreviewResponse,
  NearbyStartupItem,
  detectUserLocation,
  discoverNearbyStartups,
  geocodeLocationQuery,
  previewNearbyStartupEmail,
  sendEmailToNearbyStartup,
} from '../api/client';

interface StartupMapViewProps {
  onOpenResumeModal: () => void;
  onNavigateToHRRadar: () => void;
  showToast: (msg: string) => void;
}

const SECTOR_OPTIONS: Array<{ id: HRSector; label: string; color: string }> = [
  { id: 'all', label: 'All Sectors', color: '#4338ca' },
  { id: 'ai', label: 'AI & LLMs', color: '#4f46e5' },
  { id: 'datascience', label: 'Data Science', color: '#0284c7' },
  { id: 'robotics', label: 'Robotics', color: '#7c3aed' },
  { id: 'drones', label: 'Drones & UAV', color: '#059669' },
  { id: 'aviation', label: 'Aviation', color: '#d97706' },
];

const SECTOR_COLOR_MAP: Record<string, string> = {
  ai: '#4f46e5',
  datascience: '#0284c7',
  robotics: '#7c3aed',
  drones: '#059669',
  aviation: '#d97706',
};

function escapeHtml(raw: string): string {
  return (raw || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export const StartupMapView: React.FC<StartupMapViewProps> = ({
  onOpenResumeModal,
  onNavigateToHRRadar,
  showToast,
}) => {
  const [coords, setCoords] = useState<{ lat: number; lon: number; label: string; source: string } | null>(null);
  const [radiusKm, setRadiusKm] = useState<number>(30);
  const [activeSector, setActiveSector] = useState<HRSector>('all');
  const [cityQuery, setCityQuery] = useState<string>('');
  const [filterText, setFilterText] = useState<string>('');

  const [startups, setStartups] = useState<NearbyStartupItem[]>([]);
  const [selectedStartupId, setSelectedStartupId] = useState<string | null>(null);
  const [hrSettings, setHrSettings] = useState<HRSettingsData | null>(null);
  const [activeResumeInfo, setActiveResumeInfo] = useState<{
    id: string | null;
    filename: string | null;
    has_binary: boolean;
  }>({ id: null, filename: null, has_binary: false });

  const [isLocating, setIsLocating] = useState<boolean>(true);
  const [isScanning, setIsScanning] = useState<boolean>(false);
  const [isGeocoding, setIsGeocoding] = useState<boolean>(false);
  const [sendingId, setSendingId] = useState<string | null>(null);
  const [copiedValue, setCopiedValue] = useState<string | null>(null);

  // Preview / Compose Dialog
  const previewDialogRef = useRef<HTMLDialogElement>(null);
  const [previewStartup, setPreviewStartup] = useState<NearbyStartupItem | null>(null);
  const [previewData, setPreviewData] = useState<NearbyEmailPreviewResponse | null>(null);
  const [isLoadingPreview, setIsLoadingPreview] = useState<boolean>(false);
  const [draftRecipientEmail, setDraftRecipientEmail] = useState<string>('');
  const [draftSubject, setDraftSubject] = useState<string>('');
  const [draftBody, setDraftBody] = useState<string>('');
  const [draftResumeSource, setDraftResumeSource] = useState<'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx'>('auto');
  const [isSendingPreview, setIsSendingPreview] = useState<boolean>(false);

  // Leaflet refs
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const markerByIdRef = useRef<Record<string, L.CircleMarker>>({});

  const runNearbyDiscovery = useCallback(
    async (lat: number, lon: number, rad: number, sec: HRSector, customLabel?: string) => {
      try {
        setIsScanning(true);
        const res = await discoverNearbyStartups({
          latitude: lat,
          longitude: lon,
          radius_km: rad,
          sector: sec,
        });
        setStartups(res.startups);
        setHrSettings(res.settings);
        setActiveResumeInfo(res.active_resume);
        setCoords((prev) => ({
          lat: res.center.latitude,
          lon: res.center.longitude,
          label: customLabel || res.center.label || prev?.label || `${lat.toFixed(3)}, ${lon.toFixed(3)}`,
          source: prev?.source || 'detected',
        }));
      } catch (err) {
        console.error('Nearby startup scan failed', err);
        showToast('Failed to scan nearby startups. Please try again.');
      } finally {
        setIsScanning(false);
      }
    },
    [showToast]
  );

  const detectAndScanLocation = useCallback(async () => {
    setIsLocating(true);

    const fallbackToIP = async () => {
      try {
        const ipLoc = await detectUserLocation();
        setCoords({
          lat: ipLoc.latitude,
          lon: ipLoc.longitude,
          label: ipLoc.label,
          source: ipLoc.source,
        });
        setIsLocating(false);
        await runNearbyDiscovery(ipLoc.latitude, ipLoc.longitude, radiusKm, activeSector, ipLoc.label);
      } catch {
        // Default fallback Bengaluru hub
        const defLat = 12.9716;
        const defLon = 77.5946;
        setCoords({ lat: defLat, lon: defLon, label: 'Bengaluru, India', source: 'default' });
        setIsLocating(false);
        await runNearbyDiscovery(defLat, defLon, radiusKm, activeSector, 'Bengaluru, India');
      }
    };

    if (typeof navigator !== 'undefined' && navigator.geolocation) {
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          const lat = pos.coords.latitude;
          const lon = pos.coords.longitude;
          setCoords({ lat, lon, label: 'Your Live GPS Location', source: 'browser_gps' });
          setIsLocating(false);
          showToast('Live GPS location detected. Scanning nearby startups...');
          await runNearbyDiscovery(lat, lon, radiusKm, activeSector);
        },
        async () => {
          await fallbackToIP();
        },
        { enableHighAccuracy: false, timeout: 4500, maximumAge: 60000 }
      );
    } else {
      await fallbackToIP();
    }
  }, [activeSector, radiusKm, runNearbyDiscovery, showToast]);

  useEffect(() => {
    detectAndScanLocation();
    // Run once on initial mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Initialize Leaflet map instance cleanly
  useEffect(() => {
    if (!mapContainerRef.current || mapInstanceRef.current) return;

    const initialLat = coords?.lat ?? 12.9716;
    const initialLon = coords?.lon ?? 77.5946;
    const map = L.map(mapContainerRef.current, {
      center: [initialLat, initialLon],
      zoom: 11,
      zoomControl: true,
    });

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(map);

    const layerGroup = L.layerGroup().addTo(map);
    mapInstanceRef.current = map;
    markersLayerRef.current = layerGroup;

    return () => {
      map.remove();
      mapInstanceRef.current = null;
      markersLayerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Update map center, radius ring, and startup markers whenever coords/startups change
  useEffect(() => {
    const map = mapInstanceRef.current;
    const layer = markersLayerRef.current;
    if (!map || !layer || !coords) return;

    layer.clearLayers();
    markerByIdRef.current = {};

    // User location circle + pin
    L.circle([coords.lat, coords.lon], {
      radius: radiusKm * 1000,
      color: '#4338ca',
      weight: 1.5,
      opacity: 0.45,
      fillColor: '#4338ca',
      fillOpacity: 0.06,
    }).addTo(layer);

    const userMarker = L.circleMarker([coords.lat, coords.lon], {
      radius: 9,
      color: '#ffffff',
      weight: 3,
      fillColor: '#0d1633',
      fillOpacity: 1,
    }).addTo(layer);
    userMarker.bindPopup(
      `<div style="font-family:sans-serif;min-width:160px;">
        <div style="font-weight:700;color:#0f172a;font-size:13px;">Your Location</div>
        <div style="color:#475569;font-size:11px;margin-top:2px;">${escapeHtml(coords.label)}</div>
      </div>`
    );

    const boundsPoints: L.LatLngExpression[] = [[coords.lat, coords.lon]];

    startups.forEach((st) => {
      const color = SECTOR_COLOR_MAP[st.sector] || '#4338ca';
      const isSelected = st.id === selectedStartupId;
      const marker = L.circleMarker([st.latitude, st.longitude], {
        radius: isSelected ? 10 : 7,
        color: '#ffffff',
        weight: isSelected ? 3 : 2,
        fillColor: color,
        fillOpacity: 0.95,
      }).addTo(layer);

      const contactLines: string[] = [];
      if (st.phone) contactLines.push(`<div><strong>Phone:</strong> ${escapeHtml(st.phone)}</div>`);
      if (st.email) contactLines.push(`<div><strong>Email:</strong> ${escapeHtml(st.email)}</div>`);
      if (st.linkedin_url) {
        contactLines.push(
          `<div><a href="${escapeHtml(st.linkedin_url)}" target="_blank" rel="noopener noreferrer" style="color:#4338ca;font-weight:600;">LinkedIn Profile</a></div>`
        );
      }

      marker.bindPopup(
        `<div style="font-family:sans-serif;min-width:210px;line-height:1.45;">
          <div style="font-weight:700;color:#0f172a;font-size:14px;">${escapeHtml(st.name)}</div>
          <div style="color:#4338ca;font-size:11px;font-weight:600;margin-bottom:4px;">${escapeHtml(st.sector_label)}${st.distance_km !== null && st.distance_km !== undefined ? ` &bull; ${st.distance_km} km away` : ''}</div>
          <div style="color:#475569;font-size:11px;margin-bottom:6px;">${escapeHtml(st.address || st.city)}</div>
          <div style="font-size:11px;color:#0f172a;">${contactLines.join('') || 'Click Email button on card to reach out'}</div>
        </div>`
      );

      marker.on('click', () => {
        setSelectedStartupId(st.id);
      });

      markerByIdRef.current[st.id] = marker;
      boundsPoints.push([st.latitude, st.longitude]);
    });

    if (boundsPoints.length > 1) {
      map.fitBounds(L.latLngBounds(boundsPoints), { padding: [36, 36], maxZoom: 13 });
    } else {
      map.setView([coords.lat, coords.lon], 12);
    }
  }, [coords, radiusKm, selectedStartupId, startups]);

  const handleCitySearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cityQuery.trim()) return;
    try {
      setIsGeocoding(true);
      const geo = await geocodeLocationQuery(cityQuery.trim());
      setCoords({
        lat: geo.latitude,
        lon: geo.longitude,
        label: geo.label,
        source: 'manual_city',
      });
      showToast(`Centered map on ${geo.label}`);
      await runNearbyDiscovery(geo.latitude, geo.longitude, radiusKm, activeSector, geo.label);
    } catch (err: any) {
      showToast(err?.response?.data?.detail || `Could not find "${cityQuery.trim()}".`);
    } finally {
      setIsGeocoding(false);
    }
  };

  const handleFocusStartupOnMap = (st: NearbyStartupItem) => {
    setSelectedStartupId(st.id);
    const map = mapInstanceRef.current;
    const marker = markerByIdRef.current[st.id];
    if (map) {
      map.setView([st.latitude, st.longitude], 14, { animate: true });
    }
    if (marker) {
      marker.openPopup();
    }
  };

  const handleCopy = (val: string, label: string) => {
    navigator.clipboard.writeText(val);
    setCopiedValue(val);
    showToast(`Copied ${label}: ${val}`);
    setTimeout(() => setCopiedValue(null), 2000);
  };

  const handleOpenPreview = async (st: NearbyStartupItem, overrideResumeSource?: 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx') => {
    setPreviewStartup(st);
    setDraftRecipientEmail(st.email || '');
    const chosenSource = overrideResumeSource || hrSettings?.default_resume_source || 'auto';
    setDraftResumeSource(chosenSource);
    previewDialogRef.current?.showModal();

    if (!st.email) {
      // Allow user to type email directly in preview when OSM pin had website/phone only
      setPreviewData(null);
      setDraftSubject(`Application for ${st.open_roles?.[0] || st.sector_label + ' Role'} at ${st.name}`);
      setDraftBody(
        `Hello ${st.name} Recruiting Team,\n\n` +
          `I noticed your team nearby in ${st.city || st.address || 'our area'} and would love to explore engineering and research opportunities in ${st.sector_label}.\n\n` +
          `I have attached my resume for your review.\n\nBest regards`
      );
      return;
    }

    try {
      setIsLoadingPreview(true);
      const res = await previewNearbyStartupEmail(st.id, {
        recipient_email: st.email,
        resume_source: chosenSource,
      });
      setPreviewData(res);
      setDraftRecipientEmail(res.recipient_email);
      setDraftSubject(res.subject);
      setDraftBody(res.body);
    } catch (err: any) {
      showToast(err?.response?.data?.detail || 'Could not generate email preview.');
    } finally {
      setIsLoadingPreview(false);
    }
  };

  const handleOneClickEmail = async (st: NearbyStartupItem) => {
    if (!st.email) {
      handleOpenPreview(st);
      return;
    }
    try {
      setSendingId(st.id);
      const res = await sendEmailToNearbyStartup(st.id);
      if (res.delivery_method === 'smtp' && res.success) {
        showToast(res.message);
      } else if (res.delivery_method === 'gmail_draft' && res.gmail_draft_url) {
        window.open(res.gmail_draft_url, '_blank', 'noopener,noreferrer');
        showToast('Opened Gmail Draft! Configure Gmail App Password in HR Radar Settings for 1-click auto-attach.');
      } else {
        showToast(res.error || 'Email delivery failed.');
      }
      if (coords) {
        await runNearbyDiscovery(coords.lat, coords.lon, radiusKm, activeSector, coords.label);
      }
    } catch (err: any) {
      showToast(err?.response?.data?.detail || 'Failed to send email.');
    } finally {
      setSendingId(null);
    }
  };

  const handleSendFromPreview = async () => {
    if (!previewStartup) return;
    const targetEmail = draftRecipientEmail.trim();
    if (!targetEmail || !targetEmail.includes('@')) {
      showToast('Please enter a valid recipient email address.');
      return;
    }
    try {
      setIsSendingPreview(true);
      const res = await sendEmailToNearbyStartup(previewStartup.id, {
        recipient_email: targetEmail,
        custom_subject: draftSubject,
        custom_body: draftBody,
        resume_source: draftResumeSource,
      });
      if (res.delivery_method === 'smtp' && res.success) {
        showToast(res.message);
        previewDialogRef.current?.close();
      } else if (res.delivery_method === 'gmail_draft' && res.gmail_draft_url) {
        window.open(res.gmail_draft_url, '_blank', 'noopener,noreferrer');
        showToast('Opened Gmail Draft!');
        previewDialogRef.current?.close();
      } else {
        showToast(res.error || 'Failed to send email.');
      }
      if (coords) {
        await runNearbyDiscovery(coords.lat, coords.lon, radiusKm, activeSector, coords.label);
      }
    } catch (err: any) {
      showToast(err?.response?.data?.detail || 'Could not send email.');
    } finally {
      setIsSendingPreview(false);
    }
  };

  const visibleStartups = startups.filter((st) => {
    if (!filterText.trim()) return true;
    const q = filterText.trim().toLowerCase();
    return (
      st.name.toLowerCase().includes(q) ||
      (st.address || '').toLowerCase().includes(q) ||
      (st.email || '').toLowerCase().includes(q) ||
      (st.phone || '').toLowerCase().includes(q) ||
      (st.sector_label || '').toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-7 oi-reveal">
      {/* 1. Editorial Header */}
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6 border-b border-[#d4dcf0] pb-6">
        <div>
          <span className="oi-mono-label text-[11px] text-[#4338ca] block mb-2">
            [LIVE GEO-DISCOVERY &bull; STARTUPS NEAR YOU]
          </span>
          <h1 className="font-serif text-3xl sm:text-5xl font-bold tracking-tight text-[#0f172a]">
            Nearby <em className="italic font-normal text-[#4338ca]">Startup Map</em>
          </h1>
          <p className="mt-2 text-sm text-slate-600 max-w-2xl">
            Detects your live location, maps nearby startups and tech offices, extracts Phone, Email, and LinkedIn details,
            and lets you email them your attached resume in one click.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onNavigateToHRRadar}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-full bg-white border border-[#d4dcf0] hover:border-[#4338ca] text-[#0f172a] font-mono text-[11px] uppercase tracking-[0.18em] cursor-pointer"
          >
            <SlidersHorizontal className="w-3.5 h-3.5 text-[#4338ca]" aria-hidden="true" />
            <span>Email &amp; SMTP Settings</span>
          </button>

          <button
            type="button"
            onClick={detectAndScanLocation}
            disabled={isLocating || isScanning}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white font-mono text-[11px] font-bold uppercase tracking-[0.18em] shadow-sm disabled:opacity-60 cursor-pointer"
          >
            {isLocating || isScanning ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Crosshair className="w-3.5 h-3.5" aria-hidden="true" />
            )}
            <span>{isLocating ? 'Locating...' : isScanning ? 'Scanning Area...' : 'Use My Location'}</span>
          </button>
        </div>
      </div>

      {/* 2. Resume Attachment + SMTP Readiness + Location Controls */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-[#d4dcf0] rounded-2xl p-4 space-y-3">
          <form onSubmit={handleCitySearch} className="flex flex-col sm:flex-row gap-2.5">
            <div className="relative flex-1">
              <MapPin className="w-4 h-4 text-[#4338ca] absolute left-3.5 top-1/2 -translate-y-1/2" aria-hidden="true" />
              <input
                type="text"
                value={cityQuery}
                onChange={(e) => setCityQuery(e.target.value)}
                placeholder="Jump to any city or hub (e.g. Bengaluru, Gurugram, San Francisco, Hyderabad)..."
                className="w-full pl-10 pr-4 py-2 rounded-xl border border-[#d4dcf0] bg-[#f8faff] text-sm text-[#0f172a] focus:outline-none focus:border-[#4338ca]"
              />
            </div>
            <select
              aria-label="Search radius in kilometers"
              value={radiusKm}
              onChange={(e) => {
                const nextRad = Number(e.target.value);
                setRadiusKm(nextRad);
                if (coords) runNearbyDiscovery(coords.lat, coords.lon, nextRad, activeSector, coords.label);
              }}
              className="px-3 py-2 rounded-xl border border-[#d4dcf0] bg-[#f8faff] text-sm text-[#0f172a]"
            >
              <option value={10}>10 km</option>
              <option value={25}>25 km</option>
              <option value={30}>30 km</option>
              <option value={50}>50 km</option>
              <option value={100}>100 km</option>
            </select>
            <button
              type="submit"
              disabled={isGeocoding || !cityQuery.trim()}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-[#0d1633] hover:bg-[#1e1b4b] text-white font-mono text-[11px] uppercase tracking-wider font-bold disabled:opacity-50 cursor-pointer shrink-0"
            >
              {isGeocoding ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Compass className="w-3.5 h-3.5" />}
              <span>Search Area</span>
            </button>
          </form>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <Navigation className="w-3.5 h-3.5 text-[#4338ca]" aria-hidden="true" />
              <span>
                Active Center:{' '}
                <strong className="text-[#0f172a]">
                  {coords ? coords.label : 'Detecting your coordinates...'}
                </strong>
              </span>
            </span>
            {coords && (
              <button
                type="button"
                onClick={() => runNearbyDiscovery(coords.lat, coords.lon, radiusKm, activeSector, coords.label)}
                disabled={isScanning}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-[#4338ca] hover:underline cursor-pointer"
              >
                <RefreshCw className={`w-3 h-3 ${isScanning ? 'animate-spin' : ''}`} />
                <span>Refresh Pins</span>
              </button>
            )}
          </div>
        </div>

        <div className="lg:col-span-5 bg-white border border-[#d4dcf0] rounded-2xl p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <Paperclip className="w-4 h-4 text-[#4338ca] shrink-0" aria-hidden="true" />
              <div className="min-w-0">
                <span className="font-mono text-[10px] uppercase tracking-wider text-slate-500 block">
                  Resume Attachment
                </span>
                <p className="text-xs font-semibold text-[#0f172a] truncate">
                  {activeResumeInfo.has_binary && activeResumeInfo.filename
                    ? activeResumeInfo.filename
                    : 'Auto 1-Page PDF (from Profile)'}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onOpenResumeModal}
              className="inline-flex items-center gap-1 px-3 py-1 rounded-full border border-[#d4dcf0] hover:border-[#4338ca] text-[11px] font-medium text-[#0f172a] shrink-0 cursor-pointer"
            >
              <Upload className="w-3 h-3 text-[#4338ca]" />
              <span>{activeResumeInfo.has_binary ? 'Change' : 'Upload'}</span>
            </button>
          </div>

          <div className="pt-2 border-t border-[#eef2fb] flex items-center justify-between gap-2 text-xs">
            <span className={hrSettings?.smtp_configured ? 'text-emerald-700 font-medium' : 'text-amber-700 font-medium'}>
              {hrSettings?.smtp_configured
                ? `Direct SMTP Ready (${hrSettings.smtp_user})`
                : 'Gmail Draft Mode (Add App Password in Email Settings)'}
            </span>
            <span className="font-mono text-[11px] text-slate-500">{visibleStartups.length} pins</span>
          </div>
        </div>
      </div>

      {/* 3. Sector Filter Pills + Search */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {SECTOR_OPTIONS.map((sec) => {
            const isActive = activeSector === sec.id;
            return (
              <button
                key={sec.id}
                type="button"
                onClick={() => {
                  setActiveSector(sec.id);
                  if (coords) runNearbyDiscovery(coords.lat, coords.lon, radiusKm, sec.id, coords.label);
                }}
                className={`inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-medium border transition-all cursor-pointer ${
                  isActive
                    ? 'bg-[#0d1633] text-white border-[#0d1633]'
                    : 'bg-white text-slate-700 border-[#d4dcf0] hover:border-[#4338ca]'
                }`}
              >
                <span
                  className="w-2 h-2 rounded-full"
                  style={{ backgroundColor: sec.color }}
                  aria-hidden="true"
                />
                <span>{sec.label}</span>
              </button>
            );
          })}
        </div>

        <div className="relative w-full lg:w-72">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" aria-hidden="true" />
          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Filter startups, email, phone..."
            className="w-full pl-10 pr-4 py-2 rounded-full border border-[#d4dcf0] bg-white text-sm text-[#0f172a] focus:outline-none focus:border-[#4338ca]"
          />
        </div>
      </div>

      {/* 4. Split Layout: Interactive Map + Nearby Startup Contact Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left: Live Leaflet Map */}
        <div className="lg:col-span-7 bg-white border border-[#d4dcf0] rounded-2xl overflow-hidden shadow-sm lg:sticky lg:top-24">
          <div className="px-4 py-3 border-b border-[#e6ebf7] flex items-center justify-between bg-[#f8faff]">
            <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-[#0f172a] font-bold">
              Interactive Startup Radar Map
            </span>
            <span className="text-xs text-slate-500">
              Click any pin for contact card
            </span>
          </div>
          <div
            ref={mapContainerRef}
            className="w-full h-[460px] sm:h-[540px] z-0"
            aria-label="Map of nearby startups and tech offices"
          />
        </div>

        {/* Right: Nearby Startups List with Phone, Email, LinkedIn & 1-Click Email */}
        <div className="lg:col-span-5 space-y-4 max-h-[600px] overflow-y-auto pr-1">
          {isLocating || (isScanning && startups.length === 0) ? (
            <div className="bg-white border border-[#d4dcf0] rounded-2xl p-12 flex flex-col items-center justify-center text-slate-500">
              <Loader2 className="w-7 h-7 animate-spin text-[#4338ca] mb-3" />
              <p className="text-xs font-mono uppercase tracking-[0.18em]">
                {isLocating ? 'Detecting your location...' : 'Scanning live nearby startups...'}
              </p>
            </div>
          ) : visibleStartups.length === 0 ? (
            <div className="bg-white border border-[#d4dcf0] rounded-2xl p-8 text-center space-y-2">
              <p className="font-serif text-lg font-bold text-[#0f172a]">No startups found in this radius</p>
              <p className="text-xs text-slate-500">
                Try increasing the radius to 50 km or 100 km, switching sector to All Sectors, or searching a nearby tech hub city.
              </p>
            </div>
          ) : (
            visibleStartups.map((st) => {
              const isSelected = st.id === selectedStartupId;
              const isSendingThis = sendingId === st.id;
              return (
                <article
                  key={st.id}
                  onClick={() => handleFocusStartupOnMap(st)}
                  className={`bg-white rounded-2xl p-4 border transition-all cursor-pointer space-y-3 ${
                    isSelected
                      ? 'border-[#4338ca] ring-2 ring-indigo-500/20 shadow-md'
                      : 'border-[#d4dcf0] hover:border-[#a5b4fc] shadow-sm'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-serif text-lg font-bold text-[#0f172a]">{st.name}</h3>
                        <span className="px-2 py-0.5 rounded-full bg-[#eef2ff] text-[#4338ca] font-mono text-[10px] uppercase tracking-wider">
                          {st.sector_label}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {st.distance_km !== null && st.distance_km !== undefined ? `${st.distance_km} km away` : ''}
                        {st.distance_km !== null && st.address ? ' • ' : ''}
                        {st.address || st.city}
                      </p>
                    </div>
                    <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 font-mono text-[10px] shrink-0">
                      {st.source}
                    </span>
                  </div>

                  {/* Contact Details: Phone, Email, LinkedIn, Website */}
                  <div className="space-y-1.5 bg-[#f8faff] border border-[#e6ebf7] rounded-xl p-3 text-xs">
                    {st.phone && (
                      <div className="flex items-center justify-between gap-2">
                        <a
                          href={`tel:${st.phone}`}
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1.5 text-[#0f172a] hover:text-[#4338ca] font-medium"
                        >
                          <Phone className="w-3.5 h-3.5 text-emerald-600 shrink-0" aria-hidden="true" />
                          <span>{st.phone}</span>
                        </a>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleCopy(st.phone, 'phone');
                          }}
                          className="text-slate-400 hover:text-[#4338ca] cursor-pointer"
                          aria-label="Copy phone number"
                        >
                          {copiedValue === st.phone ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                        </button>
                      </div>
                    )}

                    {st.email ? (
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 font-mono text-[#4338ca] font-semibold truncate">
                          <Mail className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                          <span className="truncate">{st.email}</span>
                        </span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleCopy(st.email, 'email');
                          }}
                          className="text-slate-400 hover:text-[#4338ca] cursor-pointer shrink-0"
                          aria-label="Copy email address"
                        >
                          {copiedValue === st.email ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                        </button>
                      </div>
                    ) : (
                      <div className="text-slate-500 italic">
                        No public email scraped on website (click Preview to enter manually)
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-3 pt-1">
                      {st.linkedin_url && (
                        <a
                          href={st.linkedin_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1 text-[#0a66c2] hover:underline font-medium"
                        >
                          <Linkedin className="w-3.5 h-3.5" aria-hidden="true" />
                          <span>LinkedIn</span>
                          <ExternalLink className="w-3 h-3" aria-hidden="true" />
                        </a>
                      )}
                      {st.website_url && (
                        <a
                          href={st.website_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1 text-slate-600 hover:text-[#4338ca]"
                        >
                          <Globe className="w-3.5 h-3.5" aria-hidden="true" />
                          <span>Website</span>
                          <ExternalLink className="w-3 h-3" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  </div>

                  {st.outreach && (
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-mono text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-lg">
                      <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>
                        {st.outreach.status === 'sent' ? 'Emailed via SMTP' : 'Gmail Draft Opened'} ({st.outreach.resume_filename})
                      </span>
                    </div>
                  )}

                  {/* 1-Click Email + Preview Actions */}
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleOneClickEmail(st);
                      }}
                      disabled={isSendingThis}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white font-mono text-[10px] font-bold uppercase tracking-[0.14em] disabled:opacity-60 cursor-pointer"
                    >
                      {isSendingThis ? <Loader2 className="w-3 h-3 animate-spin" /> : <Send className="w-3 h-3" />}
                      <span>{st.email ? (isSendingThis ? 'Sending...' : '1-Click Email + Resume') : 'Enter Email & Send'}</span>
                    </button>

                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleOpenPreview(st);
                      }}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full border border-[#d4dcf0] hover:border-[#4338ca] text-[#0f172a] font-mono text-[10px] uppercase tracking-[0.12em] cursor-pointer"
                    >
                      <FileText className="w-3 h-3 text-[#4338ca]" aria-hidden="true" />
                      <span>Preview</span>
                    </button>
                  </div>
                </article>
              );
            })
          )}
        </div>
      </div>

      {/* Preview & Compose Modal */}
      <dialog
        ref={previewDialogRef}
        className="w-full max-w-2xl rounded-2xl border border-[#d4dcf0] p-0 backdrop:bg-[#070b19]/60 shadow-2xl"
      >
        <div className="p-6 space-y-4 bg-white">
          <div className="flex items-start justify-between gap-4 border-b border-[#e6ebf7] pb-4">
            <div>
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#4338ca]">
                Startup Map Outreach
              </span>
              <h2 className="font-serif text-2xl font-bold text-[#0f172a]">
                {previewStartup?.name || 'Email Startup'}
              </h2>
            </div>
            <button
              type="button"
              onClick={() => previewDialogRef.current?.close()}
              className="p-1.5 rounded-full hover:bg-slate-100 text-slate-500 cursor-pointer"
              aria-label="Close email preview"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {isLoadingPreview ? (
            <div className="py-10 flex justify-center">
              <Loader2 className="w-6 h-6 animate-spin text-[#4338ca]" />
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 bg-[#f8faff] border border-[#e2e8f7] rounded-xl p-3">
                <div className="flex items-center gap-2 text-xs text-[#0f172a]">
                  <Paperclip className="w-4 h-4 text-[#4338ca]" />
                  <span className="font-semibold">
                    {previewData?.resume_filename || activeResumeInfo.filename || 'Resume.pdf'}
                  </span>
                </div>
                <select
                  aria-label="Resume attachment format"
                  value={draftResumeSource}
                  onChange={(e) => {
                    const nextSource = e.target.value as 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx';
                    if (previewStartup) handleOpenPreview(previewStartup, nextSource);
                  }}
                  className="px-3 py-1.5 rounded-lg border border-[#d4dcf0] bg-white text-xs text-[#0f172a]"
                >
                  <option value="auto">Auto Resume</option>
                  <option value="uploaded">Uploaded Active Resume</option>
                  <option value="iim_pdf">1-Page IIM PDF</option>
                  <option value="iim_docx">1-Page IIM DOCX</option>
                </select>
              </div>

              <div>
                <label className="block font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500 mb-1">
                  Recipient Email
                </label>
                <input
                  type="email"
                  value={draftRecipientEmail}
                  onChange={(e) => setDraftRecipientEmail(e.target.value)}
                  placeholder="careers@startup.com"
                  className="w-full px-3.5 py-2 rounded-xl border border-[#d4dcf0] text-sm text-[#0f172a]"
                />
              </div>

              <div>
                <label className="block font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500 mb-1">
                  Subject
                </label>
                <input
                  type="text"
                  value={draftSubject}
                  onChange={(e) => setDraftSubject(e.target.value)}
                  className="w-full px-3.5 py-2 rounded-xl border border-[#d4dcf0] text-sm text-[#0f172a]"
                />
              </div>

              <div>
                <label className="block font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500 mb-1">
                  Message Body
                </label>
                <textarea
                  rows={8}
                  value={draftBody}
                  onChange={(e) => setDraftBody(e.target.value)}
                  className="w-full px-3.5 py-2 rounded-xl border border-[#d4dcf0] text-sm text-[#0f172a]"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2 border-t border-[#e6ebf7]">
                <button
                  type="button"
                  onClick={() => previewDialogRef.current?.close()}
                  className="px-4 py-2 rounded-full border border-[#d4dcf0] text-xs font-medium text-slate-700 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleSendFromPreview}
                  disabled={isSendingPreview}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white font-mono text-xs font-bold uppercase tracking-wider disabled:opacity-60 cursor-pointer"
                >
                  {isSendingPreview ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                  <span>Send Email + Resume</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </dialog>
    </div>
  );
};
