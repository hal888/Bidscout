/**
 * 多端共享 API 客户端层（纯 Fetch + TypeScript 强类型，零 DOM 依赖）。
 * 后期扩展 Capacitor / React Native 时可直接复用本模块，仅需通过环境变量注入 API_BASE_URL。
 */

import type {
  AnalyticsOverview,
  BidStatus,
  BusinessConfig,
  ConfigResponse,
  DailySummaryPreviewResponse,
  JobDetail,
  JobListResponse,
  MarkdownDoc,
  NotifierSecretsUpdatePayload,
  NotifierTestResponse,
  ProposalVariant,
  RadarLogsResponse,
  RadarRunResult,
  RadarStatusResponse,
  SkillListResponse,
} from '../types/api';

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') || '';

/** 认证状态接口返回结构 */
export interface AuthStatusResponse {
  auth_enabled: boolean;
  authenticated: boolean;
  username: string | null;
  password_login_enabled: boolean;
  api_key_login_enabled: boolean;
}

/** 带 HTTP 状态码的统一 API 异常类 */
export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/** 全局 401 未认证回调（供 App 根组件注册，自动切回登录页） */
let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init?.headers as Record<string, string> | undefined),
  };

  // 安全加固：不再将任何静态密钥打包进前端代码，统一通过浏览器 HttpOnly Cookie 自动鉴权
  const res = await fetch(`${API_BASE}${path}`, {
    cache: 'no-store',
    credentials: 'include',
    ...init,
    headers,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) detail = String(errBody.detail);
    } catch {
      // ignore non-json error body
    }
    if (res.status === 401 && !path.startsWith('/api/v1/auth/') && unauthorizedHandler) {
      unauthorizedHandler();
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as T;
}

export interface JobsQueryParams {
  page?: number;
  page_size?: number;
  tab?: string;
  platform?: string;
  status?: string;
  bid_status?: string;
  proposal_skill?: string;
  min_score?: number;
  q?: string;
  start_date?: string;
  end_date?: string;
  sort_by?: 'score_desc' | 'published_desc';
}

export interface AnalyticsQueryParams {
  range?: 'today' | 'yesterday' | '7d' | '30d' | 'all';
  start_date?: string;
  end_date?: string;
  sort_by?: 'score_desc' | 'published_desc';
}

export const bidscoutApi = {
  /** 查询服务端鉴权开关与当前登录态 */
  getAuthStatus: () => request<AuthStatusResponse>('/api/v1/auth/status'),

  /** 管理员账号密码或 API Key 登录，成功后由服务端下发 HttpOnly Cookie */
  login: (payload: { username?: string; password?: string; api_key?: string }) =>
    request<AuthStatusResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  /** 退出登录并清除服务端下发的 Session Cookie */
  logout: () =>
    request<AuthStatusResponse>('/api/v1/auth/logout', {
      method: 'POST',
    }),

  getAnalyticsOverview: (params: AnalyticsQueryParams = {}) => {
    const search = new URLSearchParams();
    if (params.range) search.set('range', params.range);
    if (params.start_date) search.set('start_date', params.start_date);
    if (params.end_date) search.set('end_date', params.end_date);
    const qs = search.toString();
    return request<AnalyticsOverview>(`/api/v1/analytics/overview${qs ? `?${qs}` : ''}`);
  },

  listJobs: (params: JobsQueryParams = {}) => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        search.set(k, String(v));
      }
    });
    const qs = search.toString();
    return request<JobListResponse>(`/api/v1/jobs${qs ? `?${qs}` : ''}`);
  },

  getJobDetail: (jobId: number) => request<JobDetail>(`/api/v1/jobs/${jobId}`),

  updateBid: (
    jobId: number,
    body: { bid_status: BidStatus; bid_amount?: string; bid_notes?: string }
  ) =>
    request<JobDetail>(`/api/v1/jobs/${jobId}/bid`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  rewriteProposal: (
    jobId: number,
    body: { proposal_skill: string; apply_to_job?: boolean }
  ) =>
    request<ProposalVariant>(`/api/v1/jobs/${jobId}/rewrite`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  parseJobUrl: (url: string) =>
    request<{
      platform: string;
      url: string;
      title: string;
      description: string;
      budget_text: string | null;
      client_country: string | null;
      skills: string[];
      fetched: boolean;
      message: string;
    }>('/api/v1/jobs/parse-url', {
      method: 'POST',
      body: JSON.stringify({ url }),
    }),

  importJob: (body: {
    platform: string;
    title?: string;
    description: string;
    url?: string;
    budget_text?: string;
    client_country?: string;
    skills?: string[];
    proposal_skill?: string;
    run_ai?: boolean;
    auto_extract?: boolean;
  }) =>
    request<JobDetail>('/api/v1/jobs/import', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  listSkills: () => request<SkillListResponse>('/api/v1/skills'),

  setActiveSkill: (proposalSkill: string) =>
    request<SkillListResponse>('/api/v1/skills/active', {
      method: 'PUT',
      body: JSON.stringify({ proposal_skill: proposalSkill }),
    }),

  getSkillDoc: (skillName: string) =>
    request<MarkdownDoc>(`/api/v1/skills/${encodeURIComponent(skillName)}/doc`),

  updateSkillDoc: (skillName: string, content: string) =>
    request<MarkdownDoc>(`/api/v1/skills/${encodeURIComponent(skillName)}/doc`, {
      method: 'PUT',
      body: JSON.stringify({ content }),
    }),

  getProfileDoc: () => request<MarkdownDoc>('/api/v1/skills/profile/doc'),

  updateProfileDoc: (content: string) =>
    request<MarkdownDoc>('/api/v1/skills/profile/doc', {
      method: 'PUT',
      body: JSON.stringify({ content }),
    }),

  getConfig: () => request<ConfigResponse>('/api/v1/config'),

  updateConfig: (config: BusinessConfig) =>
    request<ConfigResponse>('/api/v1/config', {
      method: 'PUT',
      body: JSON.stringify(config),
    }),

  /** 在线保存群机器人 Webhook 与签名密钥（自动原子落盘并触发 10 秒热重载） */
  updateNotifierSecrets: (payload: NotifierSecretsUpdatePayload) =>
    request<ConfigResponse>('/api/v1/config/notifiers/secrets', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  testNotifiers: () =>
    request<NotifierTestResponse>('/api/v1/config/notifiers/test', {
      method: 'POST',
    }),

  getRadarStatus: () => request<RadarStatusResponse>('/api/v1/radar/status'),

  getRadarLogs: (lines = 120) =>
    request<RadarLogsResponse>(`/api/v1/radar/logs?lines=${lines}`),

  previewDailySummary: (summaryDate?: string) =>
    request<DailySummaryPreviewResponse>(
      `/api/v1/radar/daily-summary/preview${summaryDate ? `?summary_date=${encodeURIComponent(summaryDate)}` : ''}`
    ),

  runRadarOnce: (dryRun = false) =>
    request<RadarRunResult>(`/api/v1/radar/run-once?dry_run=${dryRun ? 'true' : 'false'}`, {
      method: 'POST',
    }),
};

