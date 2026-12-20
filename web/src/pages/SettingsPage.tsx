import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bell,
  Check,
  CheckCircle2,
  Filter,
  Loader2,
  Plus,
  Save,
  Send,
  Sliders,
  Sparkles,
  X,
  XCircle,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';
import type { BusinessConfig } from '../types/api';

interface TagEditorProps {
  label: string;
  placeholder: string;
  tags: string[];
  colorClass: string;
  onChange: (next: string[]) => void;
}

const TagEditor: React.FC<TagEditorProps> = ({
  label,
  placeholder,
  tags,
  colorClass,
  onChange,
}) => {
  const [input, setInput] = useState('');

  const addTag = () => {
    const cleaned = input.trim();
    if (!cleaned) return;
    if (!tags.some((t) => t.toLowerCase() === cleaned.toLowerCase())) {
      onChange([...tags, cleaned]);
    }
    setInput('');
  };

  return (
    <div className="space-y-2">
      <label className="text-xs font-semibold text-slate-700">{label}</label>
      <div className="flex gap-2">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              addTag();
            }
          }}
          placeholder={placeholder}
          className="flex-1 text-xs px-3 py-2 rounded-xl border border-slate-200 bg-white focus:outline-none focus:border-indigo-400"
        />
        <button
          type="button"
          onClick={addTag}
          className="inline-flex items-center gap-1 px-3 py-2 rounded-xl text-xs font-medium bg-slate-900 text-white hover:bg-slate-800 cursor-pointer"
        >
          <Plus className="w-3.5 h-3.5" />
          添加
        </button>
      </div>
      <div className="flex flex-wrap gap-1.5 max-h-40 overflow-y-auto p-2 rounded-xl bg-slate-50 border border-slate-200/70">
        {tags.length === 0 ? (
          <span className="text-xs text-slate-400 px-1">暂无关键词</span>
        ) : (
          tags.map((tag) => (
            <span
              key={tag}
              className={`inline-flex items-center gap-1 text-xs px-2.5 py-0.5 rounded-full border ${colorClass}`}
            >
              {tag}
              <button
                type="button"
                onClick={() => onChange(tags.filter((t) => t !== tag))}
                className="hover:opacity-70 cursor-pointer"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))
        )}
      </div>
    </div>
  );
};

interface SettingsPageProps {
  availableSkills: string[];
}

export const SettingsPage: React.FC<SettingsPageProps> = ({ availableSkills }) => {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<BusinessConfig | null>(null);
  const [saveMessage, setSaveMessage] = useState('');

  const { data, isLoading } = useQuery({
    queryKey: ['config'],
    queryFn: bidscoutApi.getConfig,
  });

  useEffect(() => {
    if (data) {
      const dedupe = (list: string[]) => {
        const seen = new Set<string>();
        return list.filter((item) => {
          const norm = item.trim().toLowerCase();
          if (!norm || seen.has(norm)) return false;
          seen.add(norm);
          return true;
        });
      };
      setDraft({
        scheduler: data.scheduler,
        sources: data.sources,
        filters: {
          ...data.filters,
          include_keywords: dedupe(data.filters.include_keywords),
          exclude_keywords: dedupe(data.filters.exclude_keywords),
        },
        ai: data.ai,
        notifiers: data.notifiers,
        daily_summary: data.daily_summary,
      });
    }
  }, [data]);

  const saveMutation = useMutation({
    mutationFn: () => bidscoutApi.updateConfig(draft!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['config'] });
      queryClient.invalidateQueries({ queryKey: ['skills'] });
      queryClient.invalidateQueries({ queryKey: ['radar-status'] });
      setSaveMessage('配置已校验并保存到 config.yaml');
      setTimeout(() => setSaveMessage(''), 3000);
    },
  });

  const testPushMutation = useMutation({
    mutationFn: bidscoutApi.testNotifiers,
  });

  if (isLoading || !draft || !data) {
    return (
      <div className="py-20 flex items-center justify-center text-slate-400 gap-2">
        <Loader2 className="w-5 h-5 animate-spin" />
        加载业务配置中...
      </div>
    );
  }

  const sec = data.secrets_status;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
            规则与配置中心
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            可视化管理 <code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">{data.config_path}</code>，保存时自动执行 Pydantic 强校验
          </p>
        </div>

        <button
          type="button"
          disabled={saveMutation.isPending}
          onClick={() => saveMutation.mutate()}
          className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 disabled:opacity-50 shadow-xs cursor-pointer"
        >
          {saveMutation.isPending ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : (
            <Save className="w-4 h-4" />
          )}
          保存全部配置
        </button>
      </div>

      {saveMessage && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-2.5 text-xs font-medium text-emerald-800 flex items-center gap-2">
          <Check className="w-4 h-4 text-emerald-600" />
          {saveMessage}
        </div>
      )}

      {saveMutation.isError && (
        <div className="rounded-xl bg-rose-50 border border-rose-200 px-4 py-2.5 text-xs font-medium text-rose-700">
          保存失败：{(saveMutation.error as Error).message}
        </div>
      )}

      {/* 1. L2 AI 与提案配置 */}
      <section className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-indigo-600" />
            <h2 className="text-sm font-semibold text-slate-900">L2 AI 评分与提案设置</h2>
          </div>
          <span
            className={`text-xs px-2 py-0.5 rounded-full font-medium ${
              sec.has_llm_api_key
                ? 'bg-emerald-50 text-emerald-700'
                : 'bg-amber-50 text-amber-700'
            }`}
          >
            {sec.has_llm_api_key ? `已配置模型: ${sec.llm_model}` : '未配置 LLM_API_KEY'}
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">最低推送匹配分（0-100）</span>
            <input
              type="number"
              min={0}
              max={100}
              value={draft.ai.min_push_score}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  ai: { ...draft.ai, min_push_score: Number(e.target.value) || 0 },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">英文提案建议字符数</span>
            <input
              type="number"
              min={200}
              max={5000}
              value={draft.ai.max_proposal_chars}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  ai: { ...draft.ai, max_proposal_chars: Number(e.target.value) || 1200 },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">提案译文目标语言</span>
            <select
              value={draft.ai.proposal_translation_language}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  ai: { ...draft.ai, proposal_translation_language: e.target.value },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200 bg-white"
            >
              <option value="中文">中文（简体）</option>
              <option value="繁體中文">繁體中文</option>
              <option value="日本語">日本語</option>
              <option value="한국어">한국어</option>
              <option value="Español">Español</option>
              <option value="">不翻译（仅英文提案）</option>
            </select>
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">全局默认竞标 Skill</span>
            <select
              value={draft.ai.proposal_skill}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  ai: { ...draft.ai, proposal_skill: e.target.value },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200 bg-white"
            >
              {availableSkills.map((sk) => (
                <option key={sk} value={sk}>
                  {sk}
                </option>
              ))}
            </select>
          </label>
        </div>

        {/* 分平台专属 Skill 路由配置 */}
        <div className="pt-3 border-t border-slate-100 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-1">
            <span className="text-xs font-semibold text-slate-700">
              分平台专属 Skill 路由（不同平台可使用不同文案策略）
            </span>
            <span className="text-[11px] text-slate-400">
              选择「跟随全局默认」时自动使用上方默认 Skill（Upwork 邮件自动复用 Upwork 配置）
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
            {[
              { key: 'freelancer', label: 'Freelancer.com' },
              { key: 'upwork', label: 'Upwork（含邮件/导入）' },
              { key: 'eleduck', label: '电鸭社区' },
              { key: 'v2ex', label: 'V2EX' },
              { key: 'yuanjisong', label: '猿急送' },
              { key: 'reddit', label: 'Reddit（主动拓客）' },
              { key: 'hackernews', label: 'Hacker News（主动拓客）' },
              { key: 'github_issues', label: 'GitHub Issues（主动拓客）' },
              { key: 'xiaohongshu', label: '小红书（中文破冰）' },
            ].map((plat) => {
              const currentMap = draft.ai.platform_skills || {};
              const val = currentMap[plat.key] || '';
              return (
                <label
                  key={plat.key}
                  className="flex items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/50 px-3 py-2"
                >
                  <span className="text-xs font-medium text-slate-700 truncate">{plat.label}</span>
                  <select
                    value={val}
                    onChange={(e) => {
                      const nextMap = { ...currentMap };
                      if (e.target.value) {
                        nextMap[plat.key] = e.target.value;
                      } else {
                        delete nextMap[plat.key];
                      }
                      setDraft({
                        ...draft,
                        ai: { ...draft.ai, platform_skills: nextMap },
                      });
                    }}
                    className="text-xs px-2 py-1 rounded-lg border border-slate-200 bg-white text-slate-700 max-w-[175px]"
                  >
                    <option value="">跟随全局默认</option>
                    {availableSkills.map((sk) => (
                      <option key={sk} value={sk}>
                        {sk}
                      </option>
                    ))}
                  </select>
                </label>
              );
            })}
          </div>
        </div>
      </section>

      {/* 2. L1 本地硬规则过滤 */}
      <section className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-4">
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-sky-600" />
          <h2 className="text-sm font-semibold text-slate-900">L1 本地硬规则过滤</h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">最低固定价预算（USD）</span>
            <input
              type="number"
              min={0}
              value={draft.filters.min_fixed_budget ?? ''}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  filters: {
                    ...draft.filters,
                    min_fixed_budget: e.target.value === '' ? null : Number(e.target.value),
                  },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">最低时薪预算（USD/hr）</span>
            <input
              type="number"
              min={0}
              value={draft.filters.min_hourly_budget ?? ''}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  filters: {
                    ...draft.filters,
                    min_hourly_budget: e.target.value === '' ? null : Number(e.target.value),
                  },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">最大允许已投标人数</span>
            <input
              type="number"
              min={1}
              value={draft.filters.max_bid_count ?? ''}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  filters: {
                    ...draft.filters,
                    max_bid_count: e.target.value === '' ? null : Number(e.target.value),
                  },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="flex items-center gap-2.5 pt-5 cursor-pointer">
            <input
              type="checkbox"
              checked={draft.filters.require_payment_verified}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  filters: { ...draft.filters, require_payment_verified: e.target.checked },
                })
              }
              className="w-4 h-4 rounded accent-indigo-600"
            />
            <span className="text-xs font-medium text-slate-700">仅接已验证付款雇主</span>
          </label>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-2">
          <TagEditor
            label="白名单关键词（include_keywords，至少命中一个）"
            placeholder="输入技能词回车添加，如 python、fastapi..."
            tags={draft.filters.include_keywords}
            colorClass="bg-indigo-50 text-indigo-700 border-indigo-200"
            onChange={(next) =>
              setDraft({ ...draft, filters: { ...draft.filters, include_keywords: next } })
            }
          />
          <TagEditor
            label="黑名单排除词（exclude_keywords，命中即淘汰）"
            placeholder="输入排除词回车添加，如 logo design、unpaid..."
            tags={draft.filters.exclude_keywords}
            colorClass="bg-rose-50 text-rose-700 border-rose-200"
            onChange={(next) =>
              setDraft({ ...draft, filters: { ...draft.filters, exclude_keywords: next } })
            }
          />
        </div>
      </section>

      {/* 3. 多渠道推送与测试 */}
      <section className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bell className="w-4 h-4 text-amber-500" />
            <h2 className="text-sm font-semibold text-slate-900">推送渠道与免打扰设置</h2>
          </div>
          <button
            type="button"
            disabled={testPushMutation.isPending}
            onClick={() => testPushMutation.mutate()}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
          >
            {testPushMutation.isPending ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Send className="w-3.5 h-3.5" />
            )}
            发送测试推送
          </button>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[
            {
              key: 'feishu_enabled' as const,
              label: '飞书群机器人',
              ready: sec.has_feishu_webhook,
            },
            {
              key: 'wecom_enabled' as const,
              label: '企业微信机器人',
              ready: sec.has_wecom_webhook,
            },
            {
              key: 'dingtalk_enabled' as const,
              label: '钉钉群机器人',
              ready: sec.has_dingtalk_webhook,
            },
            {
              key: 'telegram_enabled' as const,
              label: 'Telegram Bot',
              ready: sec.has_telegram_bot,
            },
          ].map((ch) => (
            <label
              key={ch.key}
              className="rounded-xl border border-slate-200 p-3 flex items-start justify-between gap-2 cursor-pointer hover:bg-slate-50"
            >
              <div>
                <div className="text-xs font-semibold text-slate-800">{ch.label}</div>
                <div
                  className={`text-[11px] mt-0.5 ${
                    ch.ready ? 'text-emerald-600' : 'text-slate-400'
                  }`}
                >
                  {ch.ready ? '.env 密钥已就绪' : '.env 未配置密钥'}
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.notifiers[ch.key]}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    notifiers: { ...draft.notifiers, [ch.key]: e.target.checked },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>
          ))}
        </div>

        {testPushMutation.data && (
          <div className="space-y-1.5 pt-1">
            {testPushMutation.data.results.map((r) => (
              <div
                key={r.channel}
                className={`text-xs px-3 py-2 rounded-xl border flex items-center gap-2 ${
                  r.success
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                    : 'bg-rose-50 border-rose-200 text-rose-700'
                }`}
              >
                {r.success ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                ) : (
                  <XCircle className="w-4 h-4 text-rose-500 shrink-0" />
                )}
                <span>
                  <strong>{r.channel}</strong>：{r.message}
                </span>
              </div>
            ))}
          </div>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-2 border-t border-slate-100">
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">夜间免打扰时段（HH:MM-HH:MM）</span>
            <input
              type="text"
              placeholder="如 02:00-07:30，留空全天推送"
              value={draft.notifiers.quiet_hours}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  notifiers: { ...draft.notifiers, quiet_hours: e.target.value },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600">每日总结推送时间（UTC+8）</span>
            <input
              type="text"
              placeholder="07:00"
              value={draft.daily_summary.time}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  daily_summary: { ...draft.daily_summary, time: e.target.value },
                })
              }
              className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200"
            />
          </label>

          <label className="flex items-center gap-2.5 pt-5 cursor-pointer">
            <input
              type="checkbox"
              checked={draft.daily_summary.enabled}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  daily_summary: { ...draft.daily_summary, enabled: e.target.checked },
                })
              }
              className="w-4 h-4 accent-indigo-600"
            />
            <span className="text-xs font-medium text-slate-700">启用每日昨日采集总结定时推送</span>
          </label>
        </div>
      </section>

      {/* 4. 采集平台勾选与轮询调度 */}
      <section className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Sliders className="w-4 h-4 text-indigo-600" />
            <h2 className="text-sm font-semibold text-slate-900">采集平台勾选与轮询间隔</h2>
          </div>
          <span className="text-xs text-slate-400">
            勾选即启用对应数据源，保存后生效（常驻采集服务需重启同步定时任务）
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          {/* Freelancer API */}
          <div
            className={`rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.freelancer.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">Freelancer.com API</div>
                <div
                  className={`text-[11px] mt-0.5 ${
                    sec.has_freelancer_token ? 'text-emerald-600' : 'text-amber-600'
                  }`}
                >
                  {sec.has_freelancer_token ? '.env Token 已就绪' : '.env 未配置 Token'}
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.freelancer.enabled}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      freelancer: { ...draft.sources.freelancer, enabled: e.target.checked },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={1}
                  disabled={!draft.sources.freelancer.enabled}
                  value={draft.scheduler.freelancer_interval_minutes}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        freelancer_interval_minutes: Math.max(1, Number(e.target.value) || 1),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">单次条数上限</span>
                <input
                  type="number"
                  min={1}
                  max={50}
                  disabled={!draft.sources.freelancer.enabled}
                  value={draft.sources.freelancer.limit_per_query}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        freelancer: {
                          ...draft.sources.freelancer,
                          limit_per_query: Math.min(50, Math.max(1, Number(e.target.value) || 15)),
                        },
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
            </div>
          </div>

          {/* 邮箱 IMAP（Upwork 等新单提醒） */}
          <div
            className={`rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.email_imap.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">邮箱 IMAP（Upwork 等）</div>
                <div
                  className={`text-[11px] mt-0.5 ${
                    sec.has_imap_credentials ? 'text-emerald-600' : 'text-amber-600'
                  }`}
                >
                  {sec.has_imap_credentials ? '.env 邮箱凭证已就绪' : '.env 未配置 IMAP 凭证'}
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.email_imap.enabled}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      email_imap: { ...draft.sources.email_imap, enabled: e.target.checked },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={1}
                  disabled={!draft.sources.email_imap.enabled}
                  value={draft.scheduler.email_interval_minutes}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        email_interval_minutes: Math.max(1, Number(e.target.value) || 1),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">回溯天数</span>
                <input
                  type="number"
                  min={1}
                  max={30}
                  disabled={!draft.sources.email_imap.enabled}
                  value={draft.sources.email_imap.lookback_days}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        email_imap: {
                          ...draft.sources.email_imap,
                          lookback_days: Math.min(30, Math.max(1, Number(e.target.value) || 1)),
                        },
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
            </div>
          </div>

          {/* 电鸭社区公开 API */}
          <div
            className={`rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.eleduck?.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">电鸭社区（eleduck）</div>
                <div className="text-[11px] mt-0.5 text-emerald-600">
                  免密钥公开接口 · 即开即用
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.eleduck?.enabled ?? false}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      eleduck: { ...draft.sources.eleduck, enabled: e.target.checked },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={1}
                  disabled={!draft.sources.eleduck?.enabled}
                  value={draft.scheduler.eleduck_interval_minutes ?? 5}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        eleduck_interval_minutes: Math.max(1, Number(e.target.value) || 1),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">每轮页数（25/页）</span>
                <input
                  type="number"
                  min={1}
                  max={5}
                  disabled={!draft.sources.eleduck?.enabled}
                  value={draft.sources.eleduck?.pages ?? 1}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        eleduck: {
                          ...draft.sources.eleduck,
                          pages: Math.min(5, Math.max(1, Number(e.target.value) || 1)),
                        },
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
            </div>
          </div>

          {/* V2EX 公开 API */}
          <div
            className={`rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.v2ex?.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">V2EX（remote / jobs）</div>
                <div className="text-[11px] mt-0.5 text-emerald-600">
                  免密钥公开 JSON API · 即开即用
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.v2ex?.enabled ?? false}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      v2ex: { ...draft.sources.v2ex, enabled: e.target.checked },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={1}
                  disabled={!draft.sources.v2ex?.enabled}
                  value={draft.scheduler.v2ex_interval_minutes ?? 5}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        v2ex_interval_minutes: Math.max(1, Number(e.target.value) || 1),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="flex items-center gap-1.5 pt-5 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={!draft.sources.v2ex?.enabled}
                  checked={draft.sources.v2ex?.only_remote_or_freelance ?? true}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        v2ex: {
                          ...draft.sources.v2ex,
                          only_remote_or_freelance: e.target.checked,
                        },
                      },
                    })
                  }
                  className="w-3.5 h-3.5 accent-indigo-600"
                />
                <span className="text-[11px] text-slate-600">仅看远程/兼职外包</span>
              </label>
            </div>
          </div>

          {/* Hacker News 自由职业雷达 */}
          <div
            className={`rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.hackernews?.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">Hacker News（主动拓客）</div>
                <div className="text-[11px] mt-0.5 text-emerald-600">
                  Algolia 官方免费 API · 欧美初创直招
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.hackernews?.enabled ?? false}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      hackernews: { ...draft.sources.hackernews, enabled: e.target.checked },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={5}
                  disabled={!draft.sources.hackernews?.enabled}
                  value={draft.scheduler.hn_interval_minutes ?? 60}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        hn_interval_minutes: Math.max(5, Number(e.target.value) || 60),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="flex items-center gap-1.5 pt-5 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={!draft.sources.hackernews?.enabled}
                  checked={draft.sources.hackernews?.only_seeking_freelancer ?? true}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        hackernews: {
                          ...draft.sources.hackernews,
                          only_seeking_freelancer: e.target.checked,
                        },
                      },
                    })
                  }
                  className="w-3.5 h-3.5 accent-indigo-600"
                />
                <span className="text-[11px] text-slate-600">仅看 SEEKING FREELANCER</span>
              </label>
            </div>
          </div>

          {/* Reddit 需求信号雷达 */}
          <div
            className={`rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.reddit?.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">Reddit 需求信号（主动拓客）</div>
                <div className="text-[11px] mt-0.5 text-emerald-600">
                  Arctic Shift 零 Key API · 明牌发单 + 隐性痛点区
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.reddit?.enabled ?? false}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      reddit: { ...draft.sources.reddit, enabled: e.target.checked },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/70">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={2}
                  disabled={!draft.sources.reddit?.enabled}
                  value={draft.scheduler.reddit_interval_minutes ?? 10}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        reddit_interval_minutes: Math.max(2, Number(e.target.value) || 10),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <div className="pt-4 text-[11px] text-slate-500 truncate">
                自动走 community-outreach 破冰 Skill
              </div>
            </div>
          </div>

          {/* GitHub Issues 开源生态定制需求 + 全网悬赏 Bounty 双模式雷达 */}
          <div
            className={`md:col-span-2 rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.github_issues?.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">
                  GitHub Issues 定制需求 + 全网悬赏 Bounty（主动拓客）
                </div>
                <div className="text-[11px] mt-0.5 text-emerald-600">
                  GitHub Search API（ETag 304 省配额 · 自动解析 $ 悬赏金额）·{' '}
                  {sec.has_github_token
                    ? '.env GITHUB_TOKEN 已就绪（30 req/min）'
                    : '免 Key 匿名可用（10 req/min，填 GITHUB_TOKEN 可提速）'}
                </div>
              </div>
              <input
                type="checkbox"
                checked={draft.sources.github_issues?.enabled ?? false}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    sources: {
                      ...draft.sources,
                      github_issues: {
                        ...(draft.sources.github_issues || {
                          enable_global_bounty: true,
                          bounty_labels: ['bounty'],
                          bounty_tech_keywords: ['python', 'typescript', 'react', 'node', 'java', 'go', 'sql', 'api', 'ai', 'llm'],
                          only_unassigned: true,
                          max_comments: 12,
                          repos: ['langgenius/dify', 'apache/superset'],
                          keywords: ['二开', '私有化', '定制', 'consultant', 'paid support', 'hire'],
                          lookback_days: 7,
                          limit_per_repo: 20,
                        }),
                        enabled: e.target.checked,
                      },
                    },
                  })
                }
                className="w-4 h-4 mt-0.5 accent-indigo-600"
              />
            </label>

            <div className="flex flex-wrap items-center gap-4 pt-2 border-t border-slate-200/70">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={!draft.sources.github_issues?.enabled}
                  checked={draft.sources.github_issues?.enable_global_bounty ?? true}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        github_issues: {
                          ...draft.sources.github_issues,
                          enable_global_bounty: e.target.checked,
                        },
                      },
                    })
                  }
                  className="w-3.5 h-3.5 accent-indigo-600"
                />
                <span className="text-[11px] font-medium text-slate-700">
                  启用全网悬赏 Bounty 搜索
                </span>
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={!draft.sources.github_issues?.enabled}
                  checked={draft.sources.github_issues?.only_unassigned ?? true}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        github_issues: {
                          ...draft.sources.github_issues,
                          only_unassigned: e.target.checked,
                        },
                      },
                    })
                  }
                  className="w-3.5 h-3.5 accent-indigo-600"
                />
                <span className="text-[11px] font-medium text-slate-700">
                  仅看无人认领（no:assignee）
                </span>
              </label>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">轮询间隔（分）</span>
                <input
                  type="number"
                  min={5}
                  disabled={!draft.sources.github_issues?.enabled}
                  value={draft.scheduler.github_issues_interval_minutes ?? 30}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      scheduler: {
                        ...draft.scheduler,
                        github_issues_interval_minutes: Math.max(5, Number(e.target.value) || 30),
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-slate-500">回溯天数 / 最大评论数</span>
                <div className="grid grid-cols-2 gap-1.5">
                  <input
                    type="number"
                    min={1}
                    max={30}
                    title="回溯天数"
                    disabled={!draft.sources.github_issues?.enabled}
                    value={draft.sources.github_issues?.lookback_days ?? 7}
                    onChange={(e) =>
                      setDraft({
                        ...draft,
                        sources: {
                          ...draft.sources,
                          github_issues: {
                            ...draft.sources.github_issues,
                            lookback_days: Math.min(30, Math.max(1, Number(e.target.value) || 7)),
                          },
                        },
                      })
                    }
                    className="w-full text-xs px-2 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                  />
                  <input
                    type="number"
                    min={0}
                    max={200}
                    title="最大允许评论数（0 不限）"
                    disabled={!draft.sources.github_issues?.enabled}
                    value={draft.sources.github_issues?.max_comments ?? 12}
                    onChange={(e) =>
                      setDraft({
                        ...draft,
                        sources: {
                          ...draft.sources,
                          github_issues: {
                            ...draft.sources.github_issues,
                            max_comments: Math.max(0, Number(e.target.value) || 0),
                          },
                        },
                      })
                    }
                    className="w-full text-xs px-2 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                  />
                </div>
              </label>
              <label className="sm:col-span-2 space-y-1">
                <span className="text-[11px] text-slate-500">
                  全网悬赏标签（逗号分隔，如 bounty）
                </span>
                <input
                  type="text"
                  disabled={!draft.sources.github_issues?.enabled || !(draft.sources.github_issues?.enable_global_bounty ?? true)}
                  placeholder="bounty, 💎 Bounty"
                  value={(draft.sources.github_issues?.bounty_labels || ['bounty']).join(', ')}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        github_issues: {
                          ...draft.sources.github_issues,
                          bounty_labels: e.target.value
                            .split(/[,，]/)
                            .map((s) => s.trim())
                            .filter(Boolean),
                        },
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="sm:col-span-2 space-y-1">
                <span className="text-[11px] text-slate-500">
                  监控仓库（owner/repo，逗号分隔）
                </span>
                <input
                  type="text"
                  disabled={!draft.sources.github_issues?.enabled}
                  placeholder="langgenius/dify, apache/superset"
                  value={(draft.sources.github_issues?.repos || []).join(', ')}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        github_issues: {
                          ...draft.sources.github_issues,
                          repos: e.target.value
                            .split(/[,，]/)
                            .map((s) => s.trim())
                            .filter(Boolean),
                        },
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
              <label className="sm:col-span-2 space-y-1">
                <span className="text-[11px] text-slate-500">
                  仓库二开意图词（逗号分隔）
                </span>
                <input
                  type="text"
                  disabled={!draft.sources.github_issues?.enabled}
                  placeholder="二开, 私有化, 定制, consultant, paid support, hire"
                  value={(draft.sources.github_issues?.keywords || []).join(', ')}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        github_issues: {
                          ...draft.sources.github_issues,
                          keywords: e.target.value
                            .split(/[,，]/)
                            .map((s) => s.trim())
                            .filter(Boolean),
                        },
                      },
                    })
                  }
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};

