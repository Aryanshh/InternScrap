import axios from 'axios';
import {
  JobListResponse,
  JobStatsResponse,
  Job,
  ResumeData,
  TailoredResumeResult,
  ApplicationItem,
  SchedulerStatus,
  UserProfile,
  LoginProfileSummary,
  AuthResponse,
  AuthUser,
  UserPreset,
  RegisterData,
} from '../types/job';

export type { Job };

const resolveApiBase = (): string => {
  const envUrl = import.meta.env.VITE_API_URL;
  if (envUrl && typeof envUrl === 'string' && envUrl.trim().length > 0) {
    return envUrl.trim().replace(/\/+$/, '');
  }
  return '/api';
};

export const API_BASE = resolveApiBase();

export const API_ORIGIN = API_BASE.startsWith('http')
  ? API_BASE.replace(/\/api\/?$/, '')
  : '';

export const resolveAssetUrl = (url?: string): string => {
  if (!url) return '';
  if (url.startsWith('http://') || url.startsWith('https://') || url.startsWith('data:')) {
    return url;
  }
  const clean = url.startsWith('/') ? url : `/${url}`;
  return `${API_ORIGIN}${clean}`;
};

const api = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('internscrap_auth_token');
  const userId = getActiveUserId();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  config.headers['X-User-Id'] = userId;
  return config;
});

export const login = async (username: string, password: string): Promise<AuthResponse> => {
  const res = await api.post<AuthResponse>('/auth/login', { username, password });
  if (res.data.token) {
    localStorage.setItem('internscrap_auth_token', res.data.token);
    setActiveUserId(res.data.user.id);
  }
  return res.data;
};

export const register = async (
  dataOrUsername: string | RegisterData,
  password?: string,
  fullName?: string
): Promise<AuthResponse> => {
  const payload =
    typeof dataOrUsername === 'string'
      ? { username: dataOrUsername, password, full_name: fullName }
      : dataOrUsername;

  const res = await api.post<AuthResponse>('/auth/register', payload);
  if (res.data.token) {
    localStorage.setItem('internscrap_auth_token', res.data.token);
    setActiveUserId(res.data.user.id);
  }
  return res.data;
};

export const getAuthPresets = async (): Promise<UserPreset[]> => {
  const res = await api.get<UserPreset[]>('/auth/presets');
  return res.data;
};

export const getCurrentAuthUser = async (): Promise<AuthUser> => {
  const res = await api.get<AuthUser>('/auth/me');
  return res.data;
};

export const getAuthToken = (): string | null => {
  const token = localStorage.getItem('internscrap_auth_token');
  const uid = localStorage.getItem('internscrap_user_id');
  if (uid?.toLowerCase() === 'demo' || token === 'token_demo') {
    clearAuth();
    return null;
  }
  return token;
};

export const clearAuth = (): void => {
  localStorage.removeItem('internscrap_auth_token');
  localStorage.removeItem('internscrap_user_id');
};

export const getJobs = async (params: Record<string, any>): Promise<JobListResponse> => {
  const cleanParams: Record<string, any> = {};
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== '' && val !== 'all') {
      cleanParams[key] = val;
    }
  });
  const res = await api.get<JobListResponse>('/jobs', { params: cleanParams });
  return res.data;
};

export const getStats = async (): Promise<JobStatsResponse> => {
  const res = await api.get<JobStatsResponse>('/jobs/stats');
  return res.data;
};

export const getCategories = async (): Promise<string[]> => {
  const res = await api.get<string[]>('/jobs/categories');
  return res.data;
};

export const triggerIngest = async (limitPerSource: number = 40): Promise<any> => {
  const res = await api.post('/ingest', null, { params: { limit_per_source: limitPerSource } });
  return res.data;
};

export const createManualJob = async (jobData: {
  title: string;
  company: string;
  location?: string;
  remote_type: string;
  category?: string;
  is_internship: boolean;
  description: string;
  apply_url?: string;
  salary_range?: string;
}): Promise<Job> => {
  const res = await api.post<Job>('/jobs/manual', jobData);
  return res.data;
};

export const verifyJobLink = async (jobId: string): Promise<any> => {
  const res = await api.post(`/jobs/${jobId}/verify-link`);
  return res.data;
};

export const getActiveResume = async (): Promise<ResumeData | null> => {
  const res = await api.get<ResumeData | null>('/resumes/active');
  return res.data;
};

export const uploadResume = async (file: File): Promise<ResumeData> => {
  const formData = new FormData();
  formData.append('file', file);
  const res = await api.post<ResumeData>('/resumes/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return res.data;
};

export const generateTailoredResume = async (jobId: string): Promise<TailoredResumeResult> => {
  const res = await api.post<TailoredResumeResult>(`/jobs/${jobId}/tailor`);
  return res.data;
};

export const checkTailoredResume = async (jobId: string): Promise<{ tailored: boolean; data?: TailoredResumeResult }> => {
  const res = await api.get<any>(`/jobs/${jobId}/tailored`);
  return res.data;
};

export const getResumeDownloadUrl = (tailoredId: string): string => {
  return `${API_BASE}/resumes/download/${tailoredId}`;
};

export const getApplications = async (status?: string): Promise<ApplicationItem[]> => {
  const res = await api.get<ApplicationItem[]>('/applications', {
    params: status && status !== 'all' ? { status } : {}
  });
  return res.data;
};

export const trackApplication = async (jobId: string, status: string = 'saved', notes: string = ''): Promise<ApplicationItem> => {
  const res = await api.post<ApplicationItem>('/applications', {
    job_id: jobId,
    status,
    notes
  });
  return res.data;
};

export const updateApplication = async (appId: string, updates: Partial<{ status: string; notes: string; applied_date: string; tailored_resume_id: string }>): Promise<ApplicationItem> => {
  const res = await api.patch<ApplicationItem>(`/applications/${appId}`, updates);
  return res.data;
};

export const deleteApplication = async (appId: string): Promise<{ success: boolean; deleted_id: string }> => {
  const res = await api.delete<{ success: boolean; deleted_id: string }>(`/applications/${appId}`);
  return res.data;
};

export const getSchedulerStatus = async (): Promise<SchedulerStatus> => {
  const res = await api.get<SchedulerStatus>('/scheduler/status');
  return res.data;
};

export const triggerScheduler = async (): Promise<any> => {
  const res = await api.post('/scheduler/trigger');
  return res.data;
};

export const getDigestLatest = async (): Promise<{ has_digest: boolean; html: string }> => {
  const res = await api.get<{ has_digest: boolean; html: string }>('/digest/latest');
  return res.data;
};

export const getDigestHtmlUrl = (): string => {
  return `${API_BASE}/digest/html`;
};

export const getActiveUserId = (): string => {
  const uid = localStorage.getItem('internscrap_user_id');
  if (!uid || uid.toLowerCase() === 'demo') {
    localStorage.removeItem('internscrap_user_id');
    return 'Aryanshh';
  }
  return uid;
};

export const setActiveUserId = (userId: string): void => {
  localStorage.setItem('internscrap_user_id', userId);
};

export const getProfilesList = async (): Promise<LoginProfileSummary[]> => {
  const res = await api.get<LoginProfileSummary[]>('/profile/list');
  return res.data;
};

export const switchProfile = async (userId: string): Promise<any> => {
  setActiveUserId(userId);
  const res = await api.post('/profile/switch', { user_id: userId });
  return res.data;
};

export const getProfile = async (userId?: string): Promise<UserProfile> => {
  const uid = userId || getActiveUserId();
  const res = await api.get<UserProfile>('/profile', { params: { user_id: uid } });
  return res.data;
};

export const updateProfile = async (data: Partial<UserProfile>, userId?: string): Promise<any> => {
  const uid = userId || getActiveUserId();
  const res = await api.put('/profile', data, { params: { user_id: uid } });
  return res.data;
};

export const syncProfileFromResume = async (userId?: string): Promise<any> => {
  const uid = userId || getActiveUserId();
  const res = await api.post('/profile/sync-from-resume', {}, { params: { user_id: uid } });
  return res.data;
};

export const getProfileDocxUrl = (userId?: string): string => {
  const uid = userId || getActiveUserId();
  return `${API_BASE}/profile/export-docx?user_id=${encodeURIComponent(uid)}`;
};

export interface AutoApplyResult {
  run_id: string;
  url: string;
  platform: string;
  status: string;
  mode: string;
  fields_filled: string[];
  fields_count: number;
  screenshot_url?: string;
  resume_attached?: string;
  timestamp: string;
  logs: string[];
}

export interface AutoApplyBatchResponse {
  success: boolean;
  mode: string;
  total_requested: number;
  total_processed: number;
  results: AutoApplyResult[];
  resume_attached?: string;
}

export const runAutoApply = async (
  urls: string[],
  mode: 'review' | 'submit' = 'review',
  theme: string = 'classic',
  customAnswers?: Record<string, string>
): Promise<AutoApplyBatchResponse> => {
  const res = await api.post<AutoApplyBatchResponse>('/auto-apply/run', {
    urls,
    mode,
    theme,
    user_id: getActiveUserId(),
    custom_answers: customAnswers,
  });
  return res.data;
};

export const getAutoApplyVault = async (): Promise<any> => {
  const res = await api.get('/auto-apply/vault', {
    params: { user_id: getActiveUserId() },
  });
  return res.data;
};

export const updateAutoApplyVault = async (data: any): Promise<any> => {
  const res = await api.put('/auto-apply/vault', data, {
    params: { user_id: getActiveUserId() },
  });
  return res.data;
};

export const getQueuedJobs = async (mode: 'saved' | 'top_matches' = 'saved'): Promise<{ count: number; mode: string; jobs: any[] }> => {
  const res = await api.get('/auto-apply/queued-jobs', {
    params: { mode, user_id: getActiveUserId() },
  });
  return res.data;
};

export const getIimPreviewUrl = (userId?: string, theme: string = 'classic'): string => {
  const uid = userId || getActiveUserId();
  return `${API_BASE}/resumes/iim-preview?user_id=${encodeURIComponent(uid)}&theme=${encodeURIComponent(theme)}`;
};

export const getIimPdfUrl = (userId?: string, theme: string = 'classic'): string => {
  const uid = userId || getActiveUserId();
  return `${API_BASE}/resumes/iim-download-pdf?user_id=${encodeURIComponent(uid)}&theme=${encodeURIComponent(theme)}`;
};

export const getIimDocxUrl = (userId?: string): string => {
  const uid = userId || getActiveUserId();
  return `${API_BASE}/resumes/iim-download-docx?user_id=${encodeURIComponent(uid)}`;
};

// =====================================================================
// DAILY 21 REMOTE DROPS & 1-CLICK BATCH APPLIER
// =====================================================================

export interface Daily21Job {
  id: string;
  title: string;
  company: string;
  location: string;
  remote_type: string;
  apply_url: string;
  apply_urls: string[];
  salary_range?: string;
  category: string;
  primary_source: string;
  posted_date?: string;
  is_internship: boolean;
  match_score: number;
  skills: string[];
  description: string;
  application_status: string; // 'queued' | 'saved' | 'applied'
}

export interface Daily21Response {
  success: boolean;
  date: string;
  user_id: string;
  total: number;
  completed_today: number;
  jobs: Daily21Job[];
}

export interface Daily21ProgressResult {
  job_id?: string;
  title?: string;
  company?: string;
  url?: string;
  platform: string;
  status: string;
  fields_filled: string[];
  fields_count: number;
  screenshot_url?: string;
  error?: string;
  logs: string[];
  timestamp?: string;
}

export interface Daily21ProgressResponse {
  success: boolean;
  batch_id: string;
  status: 'running' | 'completed' | 'failed';
  mode: 'review' | 'submit';
  theme: string;
  total: number;
  completed_count: number;
  current_index: number;
  current_job?: {
    id?: string;
    title?: string;
    company?: string;
    url?: string;
  };
  resume_attached?: string;
  results: Daily21ProgressResult[];
  logs: string[];
  started_at: string;
  finished_at?: string;
  error?: string;
}

export const getDaily21Drops = async (
  userId?: string,
  forceRefresh: boolean = false
): Promise<Daily21Response> => {
  const uid = userId || getActiveUserId();
  const res = await api.get<Daily21Response>('/daily-21', {
    params: { user_id: uid, force_refresh: forceRefresh },
  });
  return res.data;
};

export const triggerDaily21ApplyAll = async (
  payload: {
    mode?: 'review' | 'submit';
    theme?: string;
    custom_answers?: Record<string, string>;
    job_ids?: string[];
  },
  userId?: string
): Promise<{ success: boolean; message: string; batch_id: string; total: number; mode: string }> => {
  const uid = userId || getActiveUserId();
  const res = await api.post('/daily-21/apply-all', payload, {
    params: { user_id: uid },
  });
  return res.data;
};

export const getDaily21Progress = async (
  batchId: string
): Promise<Daily21ProgressResponse> => {
  const res = await api.get<Daily21ProgressResponse>(`/daily-21/progress/${batchId}`);
  return res.data;
};

// =====================================================================
// =====================================================================
// THREADS OPPORTUNITY RADAR (GRAPHIC, TECH, PROJECT)
// =====================================================================

export type ThreadsVertical = 'all' | 'project' | 'internship' | 'tech' | 'collab' | 'graphic';

export interface ThreadsOpportunityItem extends Job {
  vertical: string;
}

export interface ThreadsScannerConfig {
  enabled_verticals: string[];
  keywords: Record<string, string[]>;
  scan_interval_minutes: number;
  auto_demo_fallback: boolean;
  send_email_alerts: boolean;
  providers: {
    meta_api_configured: boolean;
    meta_api_token_preview: string;
    apify_configured: boolean;
    apify_actor_id: string;
    webhook_configured: boolean;
    webhook_preview: string;
    telegram_configured: boolean;
  };
  last_scan_at: string | null;
  last_scan_report: {
    active_adapter?: string;
    adapter_statuses?: Array<{
      adapter: string;
      status: string;
      fetched?: number;
      detail?: string;
    }>;
    queries_used?: string[];
    raw_posts_inspected?: number;
    opportunities_matched?: number;
    self_promo_filtered_count?: number;
    vertical_breakdown?: Record<string, number>;
  } | null;
  recent_alerts?: Array<{
    timestamp: string;
    opportunities_count: number;
    titles: string[];
  }>;
}

export interface ThreadsOpportunitiesResponse {
  count: number;
  vertical_counts: Record<ThreadsVertical | string, number>;
  opportunities: ThreadsOpportunityItem[];
  scanner_status: ThreadsScannerConfig;
}

export interface ThreadsScanResponse {
  success: boolean;
  newly_added: number;
  merged_existing: number;
  total_scanned_opportunities: number;
  scan_report: ThreadsScannerConfig['last_scan_report'];
  alert_summary?: {
    sent_count: number;
    channels?: Record<string, unknown>;
  } | null;
}

export const getThreadsOpportunities = async (
  vertical: ThreadsVertical = 'all',
  search: string = ''
): Promise<ThreadsOpportunitiesResponse> => {
  const res = await api.get<ThreadsOpportunitiesResponse>('/threads/opportunities', {
    params: { vertical, search: search || undefined },
  });
  return res.data;
};

export const triggerThreadsScan = async (payload?: {
  verticals?: string[];
  mode?: 'auto' | 'meta_api' | 'apify' | 'fediverse';
  send_alerts?: boolean;
}): Promise<ThreadsScanResponse> => {
  const res = await api.post<ThreadsScanResponse>('/threads/scan', payload || { mode: 'auto', send_alerts: true });
  return res.data;
};

export const parseThreadsPostUrl = async (
  url: string
): Promise<{ success: boolean; action: string; job: ThreadsOpportunityItem }> => {
  const res = await api.post<{ success: boolean; action: string; job: ThreadsOpportunityItem }>(
    '/threads/parse-url',
    { url }
  );
  return res.data;
};

export const getThreadsConfig = async (): Promise<ThreadsScannerConfig> => {
  const res = await api.get<ThreadsScannerConfig>('/threads/config');
  return res.data;
};

export const updateThreadsConfig = async (payload: {
  enabled_verticals?: string[];
  keywords?: Record<string, string[]>;
  scan_interval_minutes?: number;
  auto_demo_fallback?: boolean;
  send_email_alerts?: boolean;
  access_token?: string;
  apify_token?: string;
  apify_actor_id?: string;
  webhook_url?: string;
  telegram_bot_token?: string;
  telegram_chat_id?: string;
}): Promise<{ success: boolean; config: ThreadsScannerConfig }> => {
  const res = await api.put<{ success: boolean; config: ThreadsScannerConfig }>('/threads/config', payload);
  return res.data;
};

export const triggerTestThreadsAlert = async (): Promise<{ success: boolean; delivery: any }> => {
  const res = await api.post<{ success: boolean; delivery: any }>('/threads/test-alert');
  return res.data;
};

// GOOGLE FORMS SCRAPER & AUTO-REGISTRANT
// =====================================================================

export interface GoogleFormRegistrationResult {
  run_id: string;
  url: string;
  form_title: string;
  platform: string;
  status: string;
  mode: string;
  fields_filled: string[];
  fields_count: number;
  screenshot?: string;
  timestamp: string;
  logs: string[];
}

export const getGoogleFormJobs = async (): Promise<{ count: number; jobs: Job[] }> => {
  const res = await api.get<{ count: number; jobs: Job[] }>('/google-forms/jobs');
  return res.data;
};

export const scrapeGoogleForms = async (): Promise<{ success: boolean; newly_added: number; total_scraped: number }> => {
  const res = await api.post<{ success: boolean; newly_added: number; total_scraped: number }>('/google-forms/scrape');
  return res.data;
};

export const parseGoogleFormUrl = async (url: string): Promise<{ success: boolean; action: string; job: Job }> => {
  const res = await api.post<{ success: boolean; action: string; job: Job }>('/google-forms/parse-url', { url });
  return res.data;
};

export const registerOnGoogleForm = async (payload: {
  url: string;
  mode?: 'review' | 'submit';
  user_id?: string;
  custom_answers?: Record<string, string>;
}): Promise<{ success: boolean; result: GoogleFormRegistrationResult }> => {
  const uid = payload.user_id || getActiveUserId();
  const res = await api.post<{ success: boolean; result: GoogleFormRegistrationResult }>('/google-forms/register', {
    ...payload,
    user_id: uid,
  });
  return res.data;
};

export const registerBatchGoogleForms = async (payload: {
  urls: string[];
  mode?: 'review' | 'submit';
  user_id?: string;
  custom_answers?: Record<string, string>;
}): Promise<{ success: boolean; total_requested: number; total_processed: number; results: GoogleFormRegistrationResult[] }> => {
  const uid = payload.user_id || getActiveUserId();
  const res = await api.post<{ success: boolean; total_requested: number; total_processed: number; results: GoogleFormRegistrationResult[] }>(
    '/google-forms/register-batch',
    {
      ...payload,
      user_id: uid,
    }
  );
  return res.data;
};

// =====================================================================
// HR RADAR & 1-CLICK RESUME OUTREACH
// =====================================================================

export type HRSector = 'all' | 'ai' | 'datascience' | 'robotics' | 'drones' | 'aviation';

export interface HRContactOutreachStatus {
  status: 'sent' | 'drafted' | 'failed';
  delivery_method: string;
  sent_at: string | null;
  resume_filename: string;
}

export interface HRContactItem {
  id: string;
  company: string;
  domain: string;
  hr_name: string;
  hr_role: string;
  email: string;
  sector: Exclude<HRSector, 'all'>;
  sector_label: string;
  company_type: string;
  location: string;
  open_roles: string[];
  careers_url: string;
  source: string;
  verification_status: string;
  confidence_score: number;
  notes: string;
  last_verified_at: string | null;
  outreach?: HRContactOutreachStatus | null;
}

export interface HRSettingsData {
  user_id: string;
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  smtp_configured: boolean;
  smtp_password_preview: string;
  sender_name: string;
  hunter_configured: boolean;
  hunter_key_preview: string;
  apollo_configured: boolean;
  apollo_key_preview: string;
  default_resume_source: 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx';
  default_iim_theme: 'classic' | 'executive' | 'tech';
  email_subject_template: string;
  email_body_template: string;
  preview_before_send: boolean;
}

export interface HRContactsResponse {
  count: number;
  sector_counts: Record<string, number>;
  contacts: HRContactItem[];
  settings: HRSettingsData;
  active_resume: {
    id: string | null;
    filename: string | null;
    has_binary: boolean;
  };
}

export interface HROutreachLogItem {
  id: string;
  user_id: string;
  hr_contact_id: string | null;
  recipient_email: string;
  company: string;
  sector: string;
  subject: string;
  body: string;
  resume_filename: string;
  resume_source: string;
  delivery_method: string;
  status: string;
  error_detail: string;
  sent_at: string | null;
}

export interface HREmailPreviewResponse {
  contact: HRContactItem;
  subject: string;
  body: string;
  resume_filename: string;
  resume_size_kb: number;
  resolved_resume_source: string;
  smtp_configured: boolean;
  gmail_draft_url: string;
  mailto_url: string;
}

export interface HRSendEmailResponse {
  success: boolean;
  delivery_method: 'smtp' | 'gmail_draft';
  status: 'sent' | 'drafted' | 'failed';
  message: string;
  error?: string | null;
  gmail_draft_url?: string | null;
  mailto_url?: string | null;
  resume_filename: string;
  resolved_resume_source: string;
  log: HROutreachLogItem;
}

export const getHRContacts = async (params?: {
  sector?: HRSector;
  search?: string;
}): Promise<HRContactsResponse> => {
  const res = await api.get<HRContactsResponse>('/hr/contacts', { params });
  return res.data;
};

export const discoverLiveHRContacts = async (payload?: {
  sectors?: string[];
  live_crawl_limit?: number;
}): Promise<{
  success: boolean;
  newly_added: number;
  updated: number;
  total_discovered: number;
  scan_stats: Record<string, number>;
}> => {
  const res = await api.post('/hr/discover', payload || {});
  return res.data;
};

export const lookupCompanyDomainHR = async (payload: {
  domain: string;
  company_name?: string;
  sector?: string;
}): Promise<{
  success: boolean;
  company: string;
  domain: string;
  sector: string;
  mx_valid: boolean;
  found_count: number;
  newly_added: number;
  message: string;
}> => {
  const res = await api.post('/hr/lookup-domain', payload);
  return res.data;
};

export const addManualHRContact = async (payload: {
  company: string;
  email: string;
  hr_name?: string;
  hr_role?: string;
  sector: string;
  location?: string;
  open_roles?: string[];
}): Promise<{ success: boolean; contact: HRContactItem }> => {
  const res = await api.post('/hr/contacts', payload);
  return res.data;
};

export const deleteHRContact = async (contactId: string): Promise<{ success: boolean }> => {
  const res = await api.delete(`/hr/contacts/${contactId}`);
  return res.data;
};

export const updateHRSettings = async (payload: Partial<{
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  smtp_password: string;
  clear_smtp_password: boolean;
  sender_name: string;
  hunter_api_key: string;
  clear_hunter_api_key: boolean;
  apollo_api_key: string;
  clear_apollo_api_key: boolean;
  default_resume_source: 'auto' | 'uploaded' | 'iim_pdf' | 'iim_docx';
  default_iim_theme: 'classic' | 'executive' | 'tech';
  email_subject_template: string;
  email_body_template: string;
  preview_before_send: boolean;
}>): Promise<{ success: boolean; settings: HRSettingsData }> => {
  const res = await api.put('/hr/settings', payload);
  return res.data;
};

export const testHRSMTP = async (payload?: {
  smtp_host?: string;
  smtp_port?: number;
  smtp_user?: string;
  smtp_password?: string;
}): Promise<{ success: boolean; message?: string; error?: string }> => {
  const res = await api.post('/hr/test-smtp', payload || {});
  return res.data;
};

export const previewHREmail = async (payload: {
  contact_id: string;
  role_override?: string;
  resume_source?: string;
  iim_theme?: string;
}): Promise<HREmailPreviewResponse> => {
  const res = await api.post<HREmailPreviewResponse>('/hr/preview-email', payload);
  return res.data;
};

export const sendEmailToHR = async (payload: {
  contact_id: string;
  role_override?: string;
  custom_subject?: string;
  custom_body?: string;
  resume_source?: string;
  iim_theme?: string;
}): Promise<HRSendEmailResponse> => {
  const res = await api.post<HRSendEmailResponse>('/hr/send-email', payload);
  return res.data;
};

export const getHROutreachLogs = async (): Promise<{ count: number; logs: HROutreachLogItem[] }> => {
  const res = await api.get<{ count: number; logs: HROutreachLogItem[] }>('/hr/outreach-logs');
  return res.data;
};

// =====================================================================
// NEARBY STARTUPS MAP & LOCATION-BASED OUTREACH
// =====================================================================

export type NearbyEntityType = 'all' | 'startup' | 'new_company' | 'hiring_company';

export interface NearbyStartupItem {
  id: string;
  name: string;
  domain: string;
  sector: string;
  sector_label: string;
  entity_type?: 'startup' | 'new_company' | 'hiring_company' | string;
  is_actively_hiring?: boolean;
  founded_year?: string;
  latitude: number;
  longitude: number;
  address: string;
  city: string;
  phone: string;
  email: string;
  linkedin_url: string;
  website_url: string;
  hr_name: string;
  hr_role: string;
  open_roles: string[];
  source: string;
  verification_status: string;
  hr_contact_id?: string | null;
  distance_km?: number | null;
  outreach?: HRContactOutreachStatus | null;
}

export interface NearbyDiscoverResponse {
  success: boolean;
  center: {
    latitude: number;
    longitude: number;
    label: string;
  };
  radius_km: number;
  count: number;
  osm_live_count: number;
  startups: NearbyStartupItem[];
  settings: HRSettingsData;
  active_resume: {
    id: string | null;
    filename: string | null;
    has_binary: boolean;
  };
}

export interface NearbyEmailPreviewResponse {
  startup: NearbyStartupItem;
  recipient_email: string;
  subject: string;
  body: string;
  resume_filename: string;
  resume_size_kb: number;
  resolved_resume_source: string;
  smtp_configured: boolean;
  gmail_draft_url: string;
  mailto_url: string;
}

export const detectUserLocation = async (): Promise<{
  success: boolean;
  latitude: number;
  longitude: number;
  label: string;
  source: string;
}> => {
  const res = await api.get('/nearby/detect-location');
  return res.data;
};

export const geocodeLocationQuery = async (q: string): Promise<{
  success: boolean;
  latitude: number;
  longitude: number;
  label: string;
}> => {
  const res = await api.get('/nearby/geocode', { params: { q } });
  return res.data;
};

export const discoverNearbyStartups = async (payload: {
  latitude: number;
  longitude: number;
  radius_km?: number;
  sector?: string;
  entity_type?: string;
  hiring_only?: boolean;
}): Promise<NearbyDiscoverResponse> => {
  const res = await api.post<NearbyDiscoverResponse>('/nearby/discover', payload);
  return res.data;
};

export const addCompanyToMap = async (payload: {
  name: string;
  address_or_city?: string;
  latitude?: number;
  longitude?: number;
  website_url?: string;
  email?: string;
  phone?: string;
  linkedin_url?: string;
  sector?: string;
  entity_type?: string;
  open_roles?: string[];
}): Promise<{ success: boolean; startup: NearbyStartupItem; message: string }> => {
  const res = await api.post('/nearby/companies', payload);
  return res.data;
};

export const deleteNearbyStartup = async (startupId: string): Promise<{ success: boolean }> => {
  const res = await api.delete(`/nearby/startups/${startupId}`);
  return res.data;
};

export const getNearbyStartups = async (params?: {
  latitude?: number;
  longitude?: number;
  radius_km?: number;
  sector?: string;
  entity_type?: string;
  hiring_only?: boolean;
}): Promise<{
  count: number;
  startups: NearbyStartupItem[];
  settings: HRSettingsData;
  active_resume: {
    id: string | null;
    filename: string | null;
    has_binary: boolean;
  };
}> => {
  const res = await api.get('/nearby/startups', { params });
  return res.data;
};

export const previewNearbyStartupEmail = async (
  startupId: string,
  payload?: {
    recipient_email?: string;
    role_override?: string;
    resume_source?: string;
    iim_theme?: string;
  }
): Promise<NearbyEmailPreviewResponse> => {
  const res = await api.post<NearbyEmailPreviewResponse>(`/nearby/startups/${startupId}/preview-email`, payload || {});
  return res.data;
};

export const sendEmailToNearbyStartup = async (
  startupId: string,
  payload?: {
    recipient_email?: string;
    role_override?: string;
    custom_subject?: string;
    custom_body?: string;
    resume_source?: string;
    iim_theme?: string;
  }
): Promise<HRSendEmailResponse> => {
  const res = await api.post<HRSendEmailResponse>(`/nearby/startups/${startupId}/send-email`, payload || {});
  return res.data;
};

