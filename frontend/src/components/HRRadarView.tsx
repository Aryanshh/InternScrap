import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  Bot,
  Brain,
  Check,
  CheckCircle2,
  Copy,
  Database,
  ExternalLink,
  FileText,
  Globe,
  History,
  Loader2,
  Mail,
  Navigation,
  Paperclip,
  Plane,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import {
  HRContactItem,
  HREmailPreviewResponse,
  HROutreachLogItem,
  HRSector,
  HRSettingsData,
  addManualHRContact,
  deleteHRContact,
  discoverLiveHRContacts,
  getHRContacts,
  getHROutreachLogs,
  lookupCompanyDomainHR,
  previewHREmail,
  sendEmailToHR,
  testHRSMTP,
  updateHRSettings,
} from '../api/client';

interface HRRadarViewProps {
  onOpenResumeModal: () => void;
  showToast: (msg: string) => void;
}

const SECTOR_TABS: Array<{
  id: HRSector;
  label: string;
  icon: React.ComponentType<{ className?: string; 'aria-hidden'?: boolean | 'true' | 'false' }>;
}> = [
  { id: 'all', label: 'All DeepTech', icon: Activity },
  { id: 'ai', label: 'AI & LLMs', icon: Brain },
  { id: 'datascience', label: 'Data Science', icon: Database },
  { id: 'robotics', label: 'Robotics', icon: Bot },
  { id: 'drones', label: 'Drones & UAV', icon: Navigation },
  { id: 'aviation', label: 'Aviation', icon: Plane },
];

const VERIFICATION_STYLES: Record<string, { label: string; className: string }> = {
  live_scraped: {
    label: 'Live Scraped',
    className: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  },
  api_verified: {
    label: 'API Verified',
    className: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  },
  mx_verified: {
    label: 'MX Verified',
    className: 'bg-sky-50 text-sky-700 border-sky-200',
  },
  unverified: {
    label: 'Unverified',
    className: 'bg-amber-50 text-amber-700 border-amber-200',
  },
};

export const HRRadarView: React.FC<HRRadarViewProps> = ({
  onOpenResumeModal,
  showToast,
}) => {
  const [contacts, setContacts] = useState<HRContactItem[]>([]);
  const [sectorCounts, setSectorCounts] = useState<Record<string, number>>({
    all: 0,
    ai: 0,
    datascience: 0,
    robotics: 0,
    drones: 0,
    aviation: 0,
  });
  const [hrSettings, setHrSettings] = useState<HRSettingsData | null>(null);
  const [activeResumeInfo, setActiveResumeInfo] = useState<{
    id: string | null;
    filename: string | null;
    has_binary: boolean;
  }>({ id: null, filename: null, has_binary: false });

  const [activeSector, setActiveSector] = useState<HRSector>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [isDiscovering, setIsDiscovering] = useState(false);

  // Domain Lookup state
  const [lookupDomain, setLookupDomain] = useState('');
  const [lookupSector, setLookupSector] = useState<Exclude<HRSector, 'all'>>('ai');
  const [isLookingUp, setIsLookingUp] = useState(false);

  // Manual Add inline toggle
  const [showManualForm, setShowManualForm] = useState(false);
  const [manualCompany, setManualCompany] = useState('');
  const [manualEmail, setManualEmail] = useState('');
  const [manualHrName, setManualHrName] = useState('');
  const [manualSector, setManualSector] = useState<Exclude<HRSector, 'all'>>('ai');
  const [manualRole, setManualRole] = useState('');
  const [isAddingManual, setIsAddingManual] = useState(false);

  // Sending & Copy tracking
  const [sendingContactId, setSendingContactId] = useState<string | null>(null);
  const [copiedEmail, setCopiedEmail] = useState<string | null>(null);

  // History Drawer / View toggle
  const [showLogsPanel, setShowLogsPanel] = useState(false);
  const [outreachLogs, setOutreachLogs] = useState<HROutreachLogItem[]>([]);
  const [isLoadingLogs, setIsLoadingLogs] = useState(false);

  // Preview / Edit Compose Dialog
  const previewDialogRef = useRef<HTMLDialogElement>(null);
  const [previewData, setPreviewData] = useState<HREmailPreviewResponse | null>(null);
  const [isLoadingPreview, setIsLoadingPreview] = useState(false);
  const [draftSubject, setDraftSubject] = useState('');
  const [draftBody, setDraftBody] = useState('');
  const [draftResumeSource, setDraftResumeSource] = useState<'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx'>('auto');
  const [isSendingPreview, setIsSendingPreview] = useState(false);

  // Settings Dialog
  const settingsDialogRef = useRef<HTMLDialogElement>(null);
  const [smtpHost, setSmtpHost] = useState('smtp.gmail.com');
  const [smtpPort, setSmtpPort] = useState(587);
  const [smtpUser, setSmtpUser] = useState('');
  const [smtpPasswordInput, setSmtpPasswordInput] = useState('');
  const [senderName, setSenderName] = useState('');
  const [hunterKeyInput, setHunterKeyInput] = useState('');
  const [apolloKeyInput, setApolloKeyInput] = useState('');
  const [defaultResumeSource, setDefaultResumeSource] = useState<'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx'>('auto');
  const [subjectTemplate, setSubjectTemplate] = useState('');
  const [bodyTemplate, setBodyTemplate] = useState('');
  const [isSavingSettings, setIsSavingSettings] = useState(false);
  const [isTestingSmtp, setIsTestingSmtp] = useState(false);
  const [smtpTestResult, setSmtpTestResult] = useState<{ success: boolean; text: string } | null>(null);

  const loadContacts = useCallback(async () => {
    try {
      setIsLoading(true);
      const data = await getHRContacts({
        sector: activeSector,
        search: searchQuery.trim() || undefined,
      });
      setContacts(data.contacts);
      setSectorCounts(data.sector_counts);
      setHrSettings(data.settings);
      setActiveResumeInfo(data.active_resume);

      // Sync draft settings form fields
      if (data.settings) {
        setSmtpHost(data.settings.smtp_host || 'smtp.gmail.com');
        setSmtpPort(data.settings.smtp_port || 587);
        setSmtpUser(data.settings.smtp_user || '');
        setSenderName(data.settings.sender_name || '');
        setDefaultResumeSource(data.settings.default_resume_source || 'auto');
        setSubjectTemplate(data.settings.email_subject_template || '');
        setBodyTemplate(data.settings.email_body_template || '');
      }
    } catch (err) {
      console.error('Failed to load HR contacts', err);
      showToast('Failed to load HR Radar contacts.');
    } finally {
      setIsLoading(false);
    }
  }, [activeSector, searchQuery, showToast]);

  useEffect(() => {
    loadContacts();
  }, [loadContacts]);

  const loadLogs = async () => {
    try {
      setIsLoadingLogs(true);
      const res = await getHROutreachLogs();
      setOutreachLogs(res.logs);
    } catch (err) {
      console.error('Failed to load outreach logs', err);
    } finally {
      setIsLoadingLogs(false);
    }
  };

  const handleDiscoverLive = async () => {
    try {
      setIsDiscovering(true);
      const sectorsPayload = activeSector === 'all' ? undefined : [activeSector];
      const res = await discoverLiveHRContacts({
        sectors: sectorsPayload,
        live_crawl_limit: 12,
      });
      showToast(
        `Live scan finished: ${res.scan_stats?.domains_probed || 0} domains probed, ${res.scan_stats?.hn_live_hits || 0} HN live leads, ${res.newly_added} new added.`
      );
      await loadContacts();
    } catch (err) {
      console.error('Live HR discovery failed', err);
      showToast('Live HR scan failed. Please check backend connection.');
    } finally {
      setIsDiscovering(false);
    }
  };

  const handleDomainLookup = async (e: React.FormEvent) => {
    e.preventDefault();
    const dom = lookupDomain.trim();
    if (!dom) return;
    try {
      setIsLookingUp(true);
      const res = await lookupCompanyDomainHR({
        domain: dom,
        sector: lookupSector,
      });
      showToast(res.message);
      if (res.found_count > 0) {
        setLookupDomain('');
        await loadContacts();
      }
    } catch (err: any) {
      const detail = err?.response?.data?.detail || 'Domain lookup failed.';
      showToast(detail);
    } finally {
      setIsLookingUp(false);
    }
  };

  const handleManualAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualCompany.trim() || !manualEmail.trim()) return;
    try {
      setIsAddingManual(true);
      await addManualHRContact({
        company: manualCompany.trim(),
        email: manualEmail.trim(),
        hr_name: manualHrName.trim() || undefined,
        sector: manualSector,
        open_roles: manualRole.trim() ? [manualRole.trim()] : undefined,
      });
      showToast(`Added ${manualEmail.trim()} for ${manualCompany.trim()}.`);
      setManualCompany('');
      setManualEmail('');
      setManualHrName('');
      setManualRole('');
      setShowManualForm(false);
      await loadContacts();
    } catch (err: any) {
      showToast(err?.response?.data?.detail || 'Could not add HR contact.');
    } finally {
      setIsAddingManual(false);
    }
  };

  const handleCopyEmail = (email: string) => {
    navigator.clipboard.writeText(email);
    setCopiedEmail(email);
    showToast(`Copied ${email}`);
    setTimeout(() => setCopiedEmail(null), 2000);
  };

  const handleDeleteContact = async (contact: HRContactItem) => {
    try {
      await deleteHRContact(contact.id);
      showToast(`Removed ${contact.company} (${contact.email}).`);
      await loadContacts();
    } catch {
      showToast('Could not remove HR contact.');
    }
  };

  // Direct 1-Click Send with attached resume
  const handleOneClickEmail = async (contact: HRContactItem) => {
    try {
      setSendingContactId(contact.id);
      const res = await sendEmailToHR({
        contact_id: contact.id,
      });
      if (res.delivery_method === 'smtp' && res.success) {
        showToast(res.message);
      } else if (res.delivery_method === 'gmail_draft' && res.gmail_draft_url) {
        window.open(res.gmail_draft_url, '_blank', 'noopener,noreferrer');
        showToast('Opened Gmail draft! Configure Gmail App Password in Settings for 1-click auto-attach.');
      } else {
        showToast(res.error || 'Email delivery failed. Check SMTP settings.');
      }
      await loadContacts();
      if (showLogsPanel) await loadLogs();
    } catch (err: any) {
      showToast(err?.response?.data?.detail || 'Failed to send email.');
    } finally {
      setSendingContactId(null);
    }
  };

  // Preview / Edit Compose Modal
  const handleOpenPreview = async (contact: HRContactItem, overrideResumeSource?: 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx') => {
    try {
      setIsLoadingPreview(true);
      const chosenSource = overrideResumeSource || hrSettings?.default_resume_source || 'auto';
      setDraftResumeSource(chosenSource);
      previewDialogRef.current?.showModal();
      const res = await previewHREmail({
        contact_id: contact.id,
        resume_source: chosenSource,
      });
      setPreviewData(res);
      setDraftSubject(res.subject);
      setDraftBody(res.body);
    } catch (err) {
      console.error('Failed to build email preview', err);
      showToast('Could not load email preview.');
      previewDialogRef.current?.close();
    } finally {
      setIsLoadingPreview(false);
    }
  };

  const handleSendFromPreview = async () => {
    if (!previewData) return;
    try {
      setIsSendingPreview(true);
      const res = await sendEmailToHR({
        contact_id: previewData.contact.id,
        custom_subject: draftSubject,
        custom_body: draftBody,
        resume_source: draftResumeSource,
      });
      if (res.delivery_method === 'smtp' && res.success) {
        showToast(res.message);
        previewDialogRef.current?.close();
      } else if (res.delivery_method === 'gmail_draft' && res.gmail_draft_url) {
        window.open(res.gmail_draft_url, '_blank', 'noopener,noreferrer');
        showToast('Opened Gmail Compose draft! Set Gmail App Password in Settings to send directly with attachment.');
        previewDialogRef.current?.close();
      } else {
        showToast(res.error || 'Failed to dispatch email.');
      }
      await loadContacts();
      if (showLogsPanel) await loadLogs();
    } catch (err: any) {
      showToast(err?.response?.data?.detail || 'Failed to send email.');
    } finally {
      setIsSendingPreview(false);
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setIsSavingSettings(true);
      const res = await updateHRSettings({
        smtp_host: smtpHost,
        smtp_port: Number(smtpPort) || 587,
        smtp_user: smtpUser,
        smtp_password: smtpPasswordInput.trim() || undefined,
        sender_name: senderName,
        hunter_api_key: hunterKeyInput.trim() || undefined,
        apollo_api_key: apolloKeyInput.trim() || undefined,
        default_resume_source: defaultResumeSource,
        email_subject_template: subjectTemplate,
        email_body_template: bodyTemplate,
      });
      setHrSettings(res.settings);
      setSmtpPasswordInput('');
      setHunterKeyInput('');
      setApolloKeyInput('');
      showToast('HR Outreach & API settings saved.');
      settingsDialogRef.current?.close();
      await loadContacts();
    } catch {
      showToast('Failed to save HR settings.');
    } finally {
      setIsSavingSettings(false);
    }
  };

  const handleTestSMTP = async () => {
    try {
      setIsTestingSmtp(true);
      setSmtpTestResult(null);
      const res = await testHRSMTP({
        smtp_host: smtpHost,
        smtp_port: Number(smtpPort) || 587,
        smtp_user: smtpUser,
        smtp_password: smtpPasswordInput.trim() || undefined,
      });
      setSmtpTestResult({
        success: res.success,
        text: res.success ? (res.message || 'SMTP login verified!') : (res.error || 'SMTP test failed.'),
      });
    } catch {
      setSmtpTestResult({ success: false, text: 'Network error testing SMTP connection.' });
    } finally {
      setIsTestingSmtp(false);
    }
  };

  const resumeBadgeLabel = activeResumeInfo.has_binary && activeResumeInfo.filename
    ? `Uploaded: ${activeResumeInfo.filename}`
    : 'Auto 1-Page PDF Resume (from Profile)';

  return (
    <div className="space-y-8 oi-reveal">
      {/* 1. Editorial Header */}
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6 border-b border-[#d4dcf0] pb-6">
        <div>
          <span className="oi-mono-label text-[11px] text-[#4338ca] block mb-2">
            [DEEPTECH HR RADAR &bull; 1-CLICK RESUME OUTREACH]
          </span>
          <h1 className="font-serif text-3xl sm:text-5xl font-bold tracking-tight text-[#0f172a]">
            HR <em className="italic font-normal text-[#4338ca]">Outreach Radar</em>
          </h1>
          <p className="mt-2 text-sm text-slate-600 max-w-2xl">
            Live HR &amp; recruiting emails across AI, Data Science, Robotics, Drones, and Aviation companies.
            Send your attached resume in one click or customize the pitch before dispatching.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => {
              const next = !showLogsPanel;
              setShowLogsPanel(next);
              if (next) loadLogs();
            }}
            className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-full font-mono text-[11px] uppercase tracking-[0.2em] border transition-colors cursor-pointer ${
              showLogsPanel
                ? 'bg-[#0d1633] text-white border-[#0d1633]'
                : 'bg-white text-[#0f172a] border-[#d4dcf0] hover:border-[#4338ca]'
            }`}
          >
            <History className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Outreach Log</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setSmtpTestResult(null);
              settingsDialogRef.current?.showModal();
            }}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-full bg-white border border-[#d4dcf0] hover:border-[#4338ca] text-[#0f172a] font-mono text-[11px] uppercase tracking-[0.2em] transition-colors cursor-pointer"
          >
            <SlidersHorizontal className="w-3.5 h-3.5 text-[#4338ca]" aria-hidden="true" />
            <span>Email &amp; API Settings</span>
          </button>

          <button
            type="button"
            onClick={handleDiscoverLive}
            disabled={isDiscovering}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white font-mono text-[11px] font-bold uppercase tracking-[0.2em] shadow-sm transition-all disabled:opacity-60 cursor-pointer"
          >
            {isDiscovering ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            )}
            <span>{isDiscovering ? 'Scanning Live...' : 'Scan Live HR Emails'}</span>
          </button>
        </div>
      </div>

      {/* 2. Status Ribbon: Active Resume Attachment + SMTP Delivery Readiness */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white border border-[#d4dcf0] rounded-2xl p-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-10 h-10 rounded-xl bg-indigo-50 border border-indigo-100 flex items-center justify-center shrink-0">
              <Paperclip className="w-4 h-4 text-[#4338ca]" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500 block">
                Attached Resume on 1-Click Send
              </span>
              <p className="text-sm font-semibold text-[#0f172a] truncate">
                {resumeBadgeLabel}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onOpenResumeModal}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-[#d4dcf0] hover:border-[#4338ca] text-xs font-medium text-[#0f172a] shrink-0 cursor-pointer"
          >
            <Upload className="w-3.5 h-3.5 text-[#4338ca]" aria-hidden="true" />
            <span>{activeResumeInfo.has_binary ? 'Update File' : 'Upload PDF'}</span>
          </button>
        </div>

        <div className="bg-white border border-[#d4dcf0] rounded-2xl p-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div
              className={`w-10 h-10 rounded-xl border flex items-center justify-center shrink-0 ${
                hrSettings?.smtp_configured
                  ? 'bg-emerald-50 border-emerald-200'
                  : 'bg-amber-50 border-amber-200'
              }`}
            >
              <Mail
                className={`w-4 h-4 ${
                  hrSettings?.smtp_configured ? 'text-emerald-700' : 'text-amber-700'
                }`}
                aria-hidden="true"
              />
            </div>
            <div className="min-w-0">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500 block">
                Email Dispatch Mode
              </span>
              <p className="text-sm font-semibold text-[#0f172a] truncate">
                {hrSettings?.smtp_configured
                  ? `Direct SMTP Ready (${hrSettings.smtp_user})`
                  : 'Gmail Draft Fallback (Add App Password for 1-Click Send)'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => settingsDialogRef.current?.showModal()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-[#d4dcf0] hover:border-[#4338ca] text-xs font-medium text-[#4338ca] shrink-0 cursor-pointer"
          >
            <span>{hrSettings?.smtp_configured ? 'Edit SMTP' : 'Connect Gmail'}</span>
          </button>
        </div>
      </div>

      {/* 3. Live Domain Lookup + Manual Add Bar */}
      <div className="bg-white border border-[#d4dcf0] rounded-2xl p-4 sm:p-5 space-y-4">
        <form onSubmit={handleDomainLookup} className="flex flex-col md:flex-row gap-3 items-stretch md:items-center">
          <div className="relative flex-1">
            <Globe className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" aria-hidden="true" />
            <input
              type="text"
              value={lookupDomain}
              onChange={(e) => setLookupDomain(e.target.value)}
              placeholder="Find live HR emails for any domain (e.g. skydio.com, shield.ai, sarvam.ai, pixxel.space)..."
              className="w-full pl-10 pr-4 py-2.5 rounded-xl border border-[#d4dcf0] bg-[#f8faff] text-sm text-[#0f172a] focus:outline-none focus:border-[#4338ca]"
            />
          </div>
          <select
            aria-label="Target domain sector"
            value={lookupSector}
            onChange={(e) => setLookupSector(e.target.value as Exclude<HRSector, 'all'>)}
            className="px-3.5 py-2.5 rounded-xl border border-[#d4dcf0] bg-[#f8faff] text-sm text-[#0f172a] focus:outline-none focus:border-[#4338ca]"
          >
            <option value="ai">AI &amp; LLMs</option>
            <option value="datascience">Data Science</option>
            <option value="robotics">Robotics</option>
            <option value="drones">Drones &amp; UAV</option>
            <option value="aviation">Aviation</option>
          </select>
          <button
            type="submit"
            disabled={isLookingUp || !lookupDomain.trim()}
            className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-[#0d1633] hover:bg-[#1e1b4b] text-white text-xs font-mono uppercase tracking-[0.18em] font-bold disabled:opacity-50 cursor-pointer shrink-0"
          >
            {isLookingUp ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Search className="w-3.5 h-3.5" />}
            <span>{isLookingUp ? 'Probing...' : 'Lookup Domain'}</span>
          </button>
          <button
            type="button"
            onClick={() => setShowManualForm((prev) => !prev)}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl border border-[#d4dcf0] hover:border-[#4338ca] text-xs font-medium text-[#0f172a] cursor-pointer shrink-0"
          >
            <Plus className="w-3.5 h-3.5 text-[#4338ca]" aria-hidden="true" />
            <span>Add Manual</span>
          </button>
        </form>

        {showManualForm && (
          <form onSubmit={handleManualAdd} className="pt-4 border-t border-[#e6ebf7] grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3">
            <input
              type="text"
              required
              value={manualCompany}
              onChange={(e) => setManualCompany(e.target.value)}
              placeholder="Company name *"
              className="px-3 py-2 rounded-lg border border-[#d4dcf0] text-sm"
            />
            <input
              type="email"
              required
              value={manualEmail}
              onChange={(e) => setManualEmail(e.target.value)}
              placeholder="HR / Recruiter email *"
              className="px-3 py-2 rounded-lg border border-[#d4dcf0] text-sm"
            />
            <input
              type="text"
              value={manualHrName}
              onChange={(e) => setManualHrName(e.target.value)}
              placeholder="HR name (optional)"
              className="px-3 py-2 rounded-lg border border-[#d4dcf0] text-sm"
            />
            <input
              type="text"
              value={manualRole}
              onChange={(e) => setManualRole(e.target.value)}
              placeholder="Target role (e.g. Drone AI)"
              className="px-3 py-2 rounded-lg border border-[#d4dcf0] text-sm"
            />
            <select
              aria-label="Manual HR contact sector"
              value={manualSector}
              onChange={(e) => setManualSector(e.target.value as Exclude<HRSector, 'all'>)}
              className="px-3 py-2 rounded-lg border border-[#d4dcf0] text-sm"
            >
              <option value="ai">AI &amp; LLMs</option>
              <option value="datascience">Data Science</option>
              <option value="robotics">Robotics</option>
              <option value="drones">Drones &amp; UAV</option>
              <option value="aviation">Aviation</option>
            </select>
            <button
              type="submit"
              disabled={isAddingManual}
              className="px-4 py-2 rounded-lg bg-[#4338ca] text-white text-xs font-bold uppercase tracking-wider cursor-pointer disabled:opacity-60"
            >
              {isAddingManual ? 'Saving...' : 'Save HR'}
            </button>
          </form>
        )}
      </div>

      {/* 4. Outreach History Drawer (when toggled) */}
      {showLogsPanel && (
        <div className="bg-white border border-[#d4dcf0] rounded-2xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-serif text-xl font-bold text-[#0f172a]">Sent &amp; Drafted Outreach History</h2>
              <p className="text-xs text-slate-500">Every email sent or drafted through HR Radar is logged here.</p>
            </div>
            <button
              type="button"
              onClick={() => setShowLogsPanel(false)}
              className="p-1.5 rounded-full hover:bg-slate-100 text-slate-500 cursor-pointer"
              aria-label="Close outreach log"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          {isLoadingLogs ? (
            <div className="py-6 flex justify-center">
              <Loader2 className="w-5 h-5 animate-spin text-[#4338ca]" />
            </div>
          ) : outreachLogs.length === 0 ? (
            <p className="text-sm text-slate-500 py-4">No outreach emails dispatched yet.</p>
          ) : (
            <div className="divide-y divide-[#eef2fb] max-h-72 overflow-y-auto">
              {outreachLogs.map((lg) => (
                <div key={lg.id} className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-sm">
                  <div>
                    <p className="font-semibold text-[#0f172a]">
                      {lg.company} <span className="text-slate-400 font-normal">&bull;</span>{' '}
                      <span className="font-mono text-xs text-[#4338ca]">{lg.recipient_email}</span>
                    </p>
                    <p className="text-xs text-slate-600 truncate max-w-xl">{lg.subject}</p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-[11px] font-mono text-slate-500">{lg.resume_filename}</span>
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-[10px] font-mono uppercase tracking-wider border ${
                        lg.status === 'sent'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : lg.status === 'drafted'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : 'bg-rose-50 text-rose-700 border-rose-200'
                      }`}
                    >
                      {lg.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 5. Sector Tabs + Search Filter */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="DeepTech HR sectors">
          {SECTOR_TABS.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeSector === tab.id;
            const count = sectorCounts[tab.id] ?? 0;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => setActiveSector(tab.id)}
                className={`inline-flex items-center gap-2 px-4 py-2 rounded-full text-xs font-medium border transition-all cursor-pointer ${
                  isActive
                    ? 'bg-[#0d1633] text-white border-[#0d1633] shadow-sm'
                    : 'bg-white text-slate-700 border-[#d4dcf0] hover:border-[#4338ca]'
                }`}
              >
                <Icon className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{tab.label}</span>
                <span
                  className={`px-1.5 py-0.5 rounded-full text-[10px] font-mono tabular-nums ${
                    isActive ? 'bg-white/15 text-white' : 'bg-[#f1f5ff] text-[#4338ca]'
                  }`}
                >
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        <div className="relative w-full lg:w-72">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" aria-hidden="true" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter company, role, email..."
            className="w-full pl-10 pr-4 py-2 rounded-full border border-[#d4dcf0] bg-white text-sm text-[#0f172a] focus:outline-none focus:border-[#4338ca]"
          />
        </div>
      </div>

      {/* 6. HR Contacts Grid */}
      {isLoading ? (
        <div className="py-20 flex flex-col items-center justify-center text-slate-500">
          <Loader2 className="w-7 h-7 animate-spin text-[#4338ca] mb-3" />
          <p className="text-xs font-mono uppercase tracking-[0.2em]">Loading HR Radar contacts...</p>
        </div>
      ) : contacts.length === 0 ? (
        <div className="bg-white border border-[#d4dcf0] rounded-2xl p-12 text-center space-y-3">
          <p className="font-serif text-xl text-[#0f172a]">No HR contacts match your filter</p>
          <p className="text-sm text-slate-500">
            Click Scan Live HR Emails or enter a company domain above to pull live recruiting contacts.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {contacts.map((contact) => {
            const verBadge = VERIFICATION_STYLES[contact.verification_status] || VERIFICATION_STYLES.mx_verified;
            const isSendingThis = sendingContactId === contact.id;
            return (
              <article
                key={contact.id}
                className="bg-white border border-[#d4dcf0] hover:border-[#a5b4fc] rounded-2xl p-5 flex flex-col justify-between gap-4 transition-all shadow-sm"
              >
                <div className="space-y-3">
                  {/* Top Row: Company + Badges */}
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-serif text-xl font-bold text-[#0f172a]">
                          {contact.company}
                        </h3>
                        <span className="px-2.5 py-0.5 rounded-full bg-[#eef2ff] text-[#4338ca] border border-indigo-200 font-mono text-[10px] uppercase tracking-wider">
                          {contact.sector_label}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {contact.domain} &bull; {contact.company_type} &bull; {contact.location}
                      </p>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      <span
                        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px] font-mono uppercase tracking-wider border ${verBadge.className}`}
                        title={`Source: ${contact.source} (${contact.confidence_score}% confidence)`}
                      >
                        <ShieldCheck className="w-3 h-3" aria-hidden="true" />
                        <span>{verBadge.label}</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => handleDeleteContact(contact)}
                        className="p-1.5 rounded-full text-slate-400 hover:text-rose-600 hover:bg-rose-50 transition-colors cursor-pointer"
                        title="Remove contact"
                        aria-label={`Remove ${contact.company}`}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>

                  {/* HR Person & Live Email Pill */}
                  <div className="bg-[#f8faff] border border-[#e2e8f7] rounded-xl p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-[#0f172a] truncate">
                        {contact.hr_name}{' '}
                        <span className="font-normal text-slate-500">({contact.hr_role})</span>
                      </p>
                      <p className="font-mono text-xs text-[#4338ca] font-bold truncate mt-0.5">
                        {contact.email}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCopyEmail(contact.email)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-[#d4dcf0] hover:border-[#4338ca] text-[11px] font-mono text-slate-700 shrink-0 cursor-pointer"
                    >
                      {copiedEmail === contact.email ? (
                        <>
                          <Check className="w-3 h-3 text-emerald-600" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3 h-3" />
                          <span>Copy</span>
                        </>
                      )}
                    </button>
                  </div>

                  {/* Target Roles */}
                  {contact.open_roles && contact.open_roles.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {contact.open_roles.slice(0, 3).map((role, idx) => (
                        <span
                          key={idx}
                          className="px-2.5 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium"
                        >
                          {role}
                        </span>
                      ))}
                    </div>
                  )}

                  {contact.outreach && (
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-mono text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-lg">
                      <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>
                        {contact.outreach.status === 'sent' ? 'Emailed via SMTP' : 'Gmail Draft Opened'} ({contact.outreach.resume_filename})
                      </span>
                    </div>
                  )}
                </div>

                {/* Action Footer */}
                <div className="pt-3 border-t border-[#eef2fb] flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleOneClickEmail(contact)}
                      disabled={isSendingThis}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white font-mono text-[11px] font-bold uppercase tracking-[0.14em] transition-all disabled:opacity-60 cursor-pointer"
                    >
                      {isSendingThis ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                      ) : (
                        <Send className="w-3.5 h-3.5" aria-hidden="true" />
                      )}
                      <span>{isSendingThis ? 'Sending...' : '1-Click Email + Resume'}</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleOpenPreview(contact)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full border border-[#d4dcf0] hover:border-[#4338ca] text-[#0f172a] font-mono text-[11px] uppercase tracking-[0.12em] transition-colors cursor-pointer"
                    >
                      <FileText className="w-3.5 h-3.5 text-[#4338ca]" aria-hidden="true" />
                      <span>Preview</span>
                    </button>
                  </div>

                  {contact.careers_url && (
                    <a
                      href={contact.careers_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-[#4338ca]"
                    >
                      <span>Careers</span>
                      <ExternalLink className="w-3 h-3" aria-hidden="true" />
                    </a>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Preview / Edit Email Dialog */}
      <dialog
        ref={previewDialogRef}
        className="w-full max-w-2xl rounded-2xl border border-[#d4dcf0] p-0 backdrop:bg-[#070b19]/60 shadow-2xl"
      >
        <div className="p-6 space-y-5 bg-white">
          <div className="flex items-start justify-between gap-4 border-b border-[#e6ebf7] pb-4">
            <div>
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#4338ca]">
                Email Preview &amp; Customization
              </span>
              <h2 className="font-serif text-2xl font-bold text-[#0f172a]">
                {previewData?.contact.company || 'Compose Outreach'}
              </h2>
              {previewData && (
                <p className="text-xs font-mono text-slate-500 mt-0.5">
                  To: {previewData.contact.email} ({previewData.contact.hr_name})
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={() => previewDialogRef.current?.close()}
              className="p-1.5 rounded-full hover:bg-slate-100 text-slate-500 cursor-pointer"
              aria-label="Close preview"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {isLoadingPreview ? (
            <div className="py-12 flex justify-center">
              <Loader2 className="w-6 h-6 animate-spin text-[#4338ca]" />
            </div>
          ) : previewData && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-[#f8faff] border border-[#e2e8f7] rounded-xl p-3">
                <div className="flex items-center gap-2 text-xs text-[#0f172a]">
                  <Paperclip className="w-4 h-4 text-[#4338ca]" />
                  <span className="font-semibold">{previewData.resume_filename}</span>
                  <span className="text-slate-500">({previewData.resume_size_kb} KB)</span>
                </div>
                <select
                  aria-label="Resume attachment source"
                  value={draftResumeSource}
                  onChange={(e) => {
                    const nextSource = e.target.value as 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx';
                    handleOpenPreview(previewData.contact, nextSource);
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
                  Subject Line
                </label>
                <input
                  type="text"
                  value={draftSubject}
                  onChange={(e) => setDraftSubject(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#d4dcf0] text-sm text-[#0f172a]"
                />
              </div>

              <div>
                <label className="block font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500 mb-1">
                  Message Body
                </label>
                <textarea
                  rows={9}
                  value={draftBody}
                  onChange={(e) => setDraftBody(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#d4dcf0] text-sm text-[#0f172a] leading-relaxed"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-[#e6ebf7]">
                <span className="text-xs text-slate-500">
                  {previewData.smtp_configured
                    ? `Dispatches via SMTP (${hrSettings?.smtp_user}) with file attached.`
                    : 'SMTP not configured: opens Gmail draft (attach downloaded resume).'}
                </span>
                <div className="flex items-center gap-2">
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
                    <span>{previewData.smtp_configured ? 'Send Email + Resume' : 'Open Gmail Draft'}</span>
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      </dialog>

      {/* Email & API Settings Dialog */}
      <dialog
        ref={settingsDialogRef}
        className="w-full max-w-2xl rounded-2xl border border-[#d4dcf0] p-0 backdrop:bg-[#070b19]/60 shadow-2xl"
      >
        <form onSubmit={handleSaveSettings} className="p-6 space-y-5 bg-white">
          <div className="flex items-start justify-between gap-4 border-b border-[#e6ebf7] pb-4">
            <div>
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#4338ca]">
                Outreach Delivery &amp; Discovery Connectors
              </span>
              <h2 className="font-serif text-2xl font-bold text-[#0f172a]">
                HR Radar Settings
              </h2>
            </div>
            <button
              type="button"
              onClick={() => settingsDialogRef.current?.close()}
              className="p-1.5 rounded-full hover:bg-slate-100 text-slate-500 cursor-pointer"
              aria-label="Close settings"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* 1. Direct Gmail / SMTP Settings */}
          <div className="space-y-3 bg-[#f8faff] border border-[#e2e8f7] rounded-xl p-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-sm text-[#0f172a]">1. Direct 1-Click Email (Gmail App Password / SMTP)</h3>
              <button
                type="button"
                onClick={handleTestSMTP}
                disabled={isTestingSmtp}
                className="px-3 py-1 rounded-full border border-[#4338ca] text-[#4338ca] font-mono text-[10px] uppercase tracking-wider cursor-pointer disabled:opacity-60"
              >
                {isTestingSmtp ? 'Testing...' : 'Test SMTP Login'}
              </button>
            </div>
            <p className="text-xs text-slate-600">
              For Gmail: enable 2-Step Verification in Google Account Security, create a 16-character App Password, and paste it below.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">Your Gmail / Email</label>
                <input
                  type="email"
                  value={smtpUser}
                  onChange={(e) => setSmtpUser(e.target.value)}
                  placeholder="you@gmail.com"
                  className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  Gmail App Password {hrSettings?.smtp_password_preview ? `(${hrSettings.smtp_password_preview})` : ''}
                </label>
                <input
                  type="password"
                  value={smtpPasswordInput}
                  onChange={(e) => setSmtpPasswordInput(e.target.value)}
                  placeholder={hrSettings?.smtp_configured ? 'Saved (enter new to update)' : '16-char App Password'}
                  className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">SMTP Host</label>
                <input
                  type="text"
                  value={smtpHost}
                  onChange={(e) => setSmtpHost(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">Port</label>
                  <input
                    type="number"
                    value={smtpPort}
                    onChange={(e) => setSmtpPort(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">Sender Name</label>
                  <input
                    type="text"
                    value={senderName}
                    onChange={(e) => setSenderName(e.target.value)}
                    placeholder="Aryanshh"
                    className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                  />
                </div>
              </div>
            </div>
            {smtpTestResult && (
              <p className={`text-xs font-medium ${smtpTestResult.success ? 'text-emerald-700' : 'text-rose-600'}`}>
                {smtpTestResult.text}
              </p>
            )}
          </div>

          {/* 2. Optional Hunter.io & Apollo.io Enrichment Keys */}
          <div className="space-y-3 bg-[#f8faff] border border-[#e2e8f7] rounded-xl p-4">
            <h3 className="font-semibold text-sm text-[#0f172a]">2. Optional HR Contact Enrichment APIs</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  Hunter.io API Key {hrSettings?.hunter_key_preview ? `(${hrSettings.hunter_key_preview})` : ''}
                </label>
                <input
                  type="password"
                  value={hunterKeyInput}
                  onChange={(e) => setHunterKeyInput(e.target.value)}
                  placeholder={hrSettings?.hunter_configured ? 'Configured' : 'Optional free-tier key'}
                  className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  Apollo.io API Key {hrSettings?.apollo_key_preview ? `(${hrSettings.apollo_key_preview})` : ''}
                </label>
                <input
                  type="password"
                  value={apolloKeyInput}
                  onChange={(e) => setApolloKeyInput(e.target.value)}
                  placeholder={hrSettings?.apollo_configured ? 'Configured' : 'Optional API key'}
                  className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] bg-white text-sm"
                />
              </div>
            </div>
          </div>

          {/* 3. Resume Attachment & Email Template */}
          <div className="space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <h3 className="font-semibold text-sm text-[#0f172a]">3. Default Resume &amp; Outreach Template</h3>
              <select
                aria-label="Default resume attachment format"
                value={defaultResumeSource}
                onChange={(e) => setDefaultResumeSource(e.target.value as 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx')}
                className="px-3 py-1.5 rounded-lg border border-[#d4dcf0] bg-white text-xs text-[#0f172a]"
              >
                <option value="auto">Auto (Uploaded PDF/DOCX else 1-Page PDF)</option>
                <option value="uploaded">Uploaded Active Resume</option>
                <option value="iim_pdf">1-Page IIM PDF</option>
                <option value="iim_docx">1-Page IIM DOCX</option>
              </select>
            </div>
            <input
              type="text"
              value={subjectTemplate}
              onChange={(e) => setSubjectTemplate(e.target.value)}
              placeholder="Subject template"
              className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] text-sm"
            />
            <textarea
              rows={5}
              value={bodyTemplate}
              onChange={(e) => setBodyTemplate(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-[#d4dcf0] text-xs leading-relaxed font-mono"
            />
            <p className="text-[11px] text-slate-500">
              Supported placeholders: {'{{hr_greeting}}'}, {'{{company}}'}, {'{{role}}'}, {'{{sector_label}}'}, {'{{pitch}}'}, {'{{skills}}'}, {'{{portfolio_links}}'}, {'{{resume_filename}}'}, {'{{candidate_name}}'}
            </p>
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-[#e6ebf7]">
            <button
              type="button"
              onClick={() => settingsDialogRef.current?.close()}
              className="px-4 py-2 rounded-full border border-[#d4dcf0] text-xs font-medium text-slate-700 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSavingSettings}
              className="px-5 py-2 rounded-full bg-[#4338ca] hover:bg-indigo-600 text-white font-mono text-xs font-bold uppercase tracking-wider cursor-pointer disabled:opacity-60"
            >
              {isSavingSettings ? 'Saving...' : 'Save Settings'}
            </button>
          </div>
        </form>
      </dialog>
    </div>
  );
};
