export type BidStatus =
  | 'new'
  | 'bid_sent'
  | 'replied'
  | 'interviewing'
  | 'won'
  | 'lost'
  | 'ignored';

export interface ProposalVariant {
  id: number;
  job_id: number;
  skill_name: string;
  proposal_en: string;
  proposal_translation: string;
  translation_language: string;
  match_score: number | null;
  created_at: string;
}

export interface JobItem {
  id: number;
  platform: string;
  external_id: string;
  title: string;
  description: string | null;
  url: string;
  budget_text: string | null;
  bid_count: number | null;
  payment_verified: boolean | null;
  client_country: string | null;
  skills: string[];
  status: string;
  reject_reason: string | null;
  match_score: number | null;
  summary_zh: string | null;
  risk_flags: string[];
  proposal_en: string | null;
  proposal_zh: string | null;
  proposal_translation: string;
  proposal_skill: string | null;
  bid_status: BidStatus;
  bid_amount: string | null;
  bid_notes: string | null;
  bid_updated_at: string | null;
  signal_type?: string;
  published_at: string | null;
  created_at: string;
  notified_at: string | null;
}

export function formatUtc8DateTime(iso: string | null | undefined): string {
  if (!iso) return '未知';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d);
  const get = (type: string) => parts.find((p) => p.type === type)?.value || '';
  return `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}`;
}

export function getTodayUtc8Date(): string {
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date());
  const get = (type: string) => parts.find((p) => p.type === type)?.value || '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

export interface JobDetail extends JobItem {
  variants: ProposalVariant[];
}

export interface JobListResponse {
  items: JobItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface SkillInfo {
  name: string;
  description: string;
  is_active: boolean;
  path: string;
}

export interface SkillListResponse {
  active_skill: string;
  skills_dir: string;
  translation_language: string;
  items: SkillInfo[];
}

export interface MarkdownDoc {
  name: string;
  path: string;
  content: string;
}

export interface SecretsStatus {
  has_llm_api_key: boolean;
  llm_model: string;
  has_freelancer_token: boolean;
  has_github_token?: boolean;
  has_imap_credentials: boolean;
  has_wecom_webhook: boolean;
  has_dingtalk_webhook: boolean;
  has_dingtalk_secret?: boolean;
  has_feishu_webhook: boolean;
  has_feishu_secret?: boolean;
  has_telegram_bot: boolean;
  feishu_webhook_masked?: string;
  wecom_webhook_masked?: string;
  dingtalk_webhook_masked?: string;
  telegram_chat_id_masked?: string;
}

export interface NotifierSecretsUpdatePayload {
  feishu_webhook_url?: string;
  feishu_secret?: string;
  wecom_webhook_url?: string;
  dingtalk_webhook_url?: string;
  dingtalk_secret?: string;
  telegram_bot_token?: string;
  telegram_chat_id?: string;
  clear_feishu?: boolean;
  clear_wecom?: boolean;
  clear_dingtalk?: boolean;
  clear_telegram?: boolean;
}

export interface BusinessConfig {
  scheduler: {
    freelancer_interval_minutes: number;
    email_interval_minutes: number;
    eleduck_interval_minutes: number;
    v2ex_interval_minutes: number;
    hn_interval_minutes: number;
    reddit_interval_minutes: number;
    github_issues_interval_minutes: number;
  };
  sources: {
    freelancer: {
      enabled: boolean;
      limit_per_query: number;
      skill_ids: number[];
      queries: string[];
    };
    email_imap: {
      enabled: boolean;
      mailbox: string;
      mark_as_read: boolean;
      lookback_days: number;
      sender_whitelist: string[];
    };
    eleduck: {
      enabled: boolean;
      category: number;
      pages: number;
      fetch_detail: boolean;
      only_open: boolean;
      include_tags: string[];
    };
    v2ex: {
      enabled: boolean;
      nodes: string[];
      only_remote_or_freelance: boolean;
    };
    hackernews: {
      enabled: boolean;
      limit_per_story: number;
      only_seeking_freelancer: boolean;
    };
    reddit: {
      enabled: boolean;
      hiring_subreddits: string[];
      pain_subreddits: string[];
      pain_keywords: string[];
      enable_global_search?: boolean;
      enable_reddit_com_global_search?: boolean;
      tool_request_subreddits?: string[];
      global_search_queries?: string[];
      global_limit_per_query?: number;
      global_min_text_chars?: number;
      global_exclude_subreddits?: string[];
      global_business_keywords?: string[];
    };
    github_issues: {
      enabled: boolean;
      enable_global_bounty?: boolean;
      bounty_labels?: string[];
      bounty_tech_keywords?: string[];
      only_unassigned?: boolean;
      max_comments?: number;
      repos: string[];
      keywords: string[];
      lookback_days: number;
      limit_per_repo: number;
    };
  };
  filters: {
    include_keywords: string[];
    exclude_keywords: string[];
    min_fixed_budget: number | null;
    min_hourly_budget: number | null;
    max_bid_count: number | null;
    require_payment_verified: boolean;
  };
  ai: {
    enabled: boolean;
    min_push_score: number;
    max_proposal_chars: number;
    proposal_translation_language: string;
    proposal_skill: string;
    platform_skills?: Record<string, string>;
    skills_dir: string;
    temperature: number;
    profile_path: string;
  };
  notifiers: {
    wecom_enabled: boolean;
    dingtalk_enabled: boolean;
    feishu_enabled: boolean;
    telegram_enabled: boolean;
    quiet_hours: string;
  };
  daily_summary: {
    enabled: boolean;
    time: string;
    top_jobs: number;
    top_skills: number;
  };
}

export interface ConfigResponse extends BusinessConfig {
  config_path: string;
  secrets_status: SecretsStatus;
}

export interface NotifierTestResponse {
  results: Array<{
    channel: string;
    success: boolean;
    message: string;
  }>;
}

export interface RadarStatusResponse {
  db_stats: Record<string, number>;
  enabled_sources: string[];
  enabled_notifiers: string[];
  active_skill: string;
  latest_log_file: string | null;
}

export interface RadarLogsResponse {
  log_file: string | null;
  lines: string[];
}

export interface DailySummaryPreviewResponse {
  date_str: string;
  title: string;
  markdown: string;
}

export interface RadarRunResult {
  sources_run: string[];
  stats_by_source: Record<string, Record<string, number>>;
}

export interface SkillComparisonRow {
  skill_name: string;
  generated: number;
  avg_score: number;
  bid_sent: number;
  replied: number;
  won: number;
  reply_rate: number;
  win_rate: number;
}

export interface PeriodInfo {
  range: string;
  start_date: string | null;
  end_date: string | null;
  label: string;
}

export interface DailyTrendItem {
  date: string;
  total: number;
  notified: number;
  bid_sent: number;
  replied: number;
  won: number;
}

export interface KPIOverview {
  total_jobs: number;
  today_jobs: number;
  notified: number;
  inbox_pending: number;
  bid_sent: number;
  replied: number;
  won: number;
  reply_rate: number;
  win_rate: number;
}

export interface AIUsageSummary {
  total_calls: number;
  screen_calls: number;
  proposal_calls: number;
  extract_calls: number;
  saved_proposal_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cache_hit_tokens: number;
  cache_hit_rate: number;
  estimated_cost_cny: number;
}

export interface AnalyticsOverview {
  period: PeriodInfo;
  kpi: KPIOverview;
  previous_kpi: KPIOverview | null;
  daily_trend: DailyTrendItem[];
  funnel: Array<{ stage: string; count: number }>;
  skill_comparison: SkillComparisonRow[];
  by_platform: Record<string, number>;
  top_skills: Array<{ name: string; count: number }>;
  top_countries: Array<{ name: string; count: number }>;
  ai_usage?: AIUsageSummary;
}

export const BID_STATUS_META: Record<
  BidStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  new: {
    label: '待处理',
    badgeClass: 'bg-slate-100 text-slate-700 border-slate-200',
    dotClass: 'bg-slate-400',
  },
  bid_sent: {
    label: '已投递',
    badgeClass: 'bg-blue-50 text-blue-700 border-blue-200',
    dotClass: 'bg-blue-500',
  },
  replied: {
    label: '客户已回',
    badgeClass: 'bg-amber-50 text-amber-700 border-amber-200',
    dotClass: 'bg-amber-500',
  },
  interviewing: {
    label: '沟通/面试',
    badgeClass: 'bg-purple-50 text-purple-700 border-purple-200',
    dotClass: 'bg-purple-500',
  },
  won: {
    label: '已中标',
    badgeClass: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    dotClass: 'bg-emerald-500',
  },
  lost: {
    label: '未中标',
    badgeClass: 'bg-rose-50 text-rose-700 border-rose-200',
    dotClass: 'bg-rose-500',
  },
  ignored: {
    label: '已忽略',
    badgeClass: 'bg-zinc-100 text-zinc-500 border-zinc-200',
    dotClass: 'bg-zinc-400',
  },
};

