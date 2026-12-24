import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bell,
  Check,
  CheckCircle2,
  Filter,
  KeyRound,
  Loader2,
  Plus,
  Save,
  Send,
  Sliders,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';
import type { BusinessConfig, NotifierSecretsUpdatePayload } from '../types/api';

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
  const [showBotForm, setShowBotForm] = useState(false);
  const [botMessage, setBotMessage] = useState('');
  const [botError, setBotError] = useState('');
  const [botForm, setBotForm] = useState({
    feishu_webhook_url: '',
    feishu_secret: '',
    wecom_webhook_url: '',
    dingtalk_webhook_url: '',
    dingtalk_secret: '',
    telegram_bot_token: '',
    telegram_chat_id: '',
  });

  const { data, isLoading } = useQuery({
    queryKey: ['config'],
    queryFn: bidscoutApi.getConfig,
  });

  const saveBotSecretsMutation = useMutation({
    mutationFn: (payload: NotifierSecretsUpdatePayload) => bidscoutApi.updateNotifierSecrets(payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(['config'], updated);
      setBotError('');
      setBotMessage('机器人凭证已安全保存，当前页面已立即生效，后台采集器将在 10 秒内自动热重载！');
      setBotForm({
        feishu_webhook_url: '',
        feishu_secret: '',
        wecom_webhook_url: '',
        dingtalk_webhook_url: '',
        dingtalk_secret: '',
        telegram_bot_token: '',
        telegram_chat_id: '',
      });
    },
    onError: (err) => {
      setBotMessage('');
      setBotError(err instanceof Error ? err.message : '保存机器人凭证失败');
    },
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
              hint: sec.feishu_webhook_masked || '',
            },
            {
              key: 'wecom_enabled' as const,
              label: '企业微信机器人',
              ready: sec.has_wecom_webhook,
              hint: sec.wecom_webhook_masked || '',
            },
            {
              key: 'dingtalk_enabled' as const,
              label: '钉钉群机器人',
              ready: sec.has_dingtalk_webhook,
              hint: sec.dingtalk_webhook_masked || '',
            },
            {
              key: 'telegram_enabled' as const,
              label: 'Telegram Bot',
              ready: sec.has_telegram_bot,
              hint: sec.telegram_chat_id_masked ? `Chat: ${sec.telegram_chat_id_masked}` : '',
            },
          ].map((ch) => (
            <label
              key={ch.key}
              className="rounded-xl border border-slate-200 p-3 flex items-start justify-between gap-2 cursor-pointer hover:bg-slate-50"
            >
              <div className="min-w-0">
                <div className="text-xs font-semibold text-slate-800">{ch.label}</div>
                <div
                  className={`text-[11px] mt-0.5 truncate ${
                    ch.ready ? 'text-emerald-600' : 'text-slate-400'
                  }`}
                  title={ch.hint || undefined}
                >
                  {ch.ready ? ch.hint || '凭证已就绪' : '未配置机器人凭证'}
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
                className="w-4 h-4 mt-0.5 accent-indigo-600 shrink-0"
              />
            </label>
          ))}
        </div>

        {/* 群机器人 Webhook 与密钥在线配置面板（留空保持不变，保存后自动热生效） */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-indigo-600" />
              <span className="text-xs font-semibold text-slate-800">
                群机器人 Webhook 与签名密钥配置
              </span>
              <span className="text-[11px] text-slate-500">
                （在线保存后免重启 10 秒内自动生效，留空项保持原值不变）
              </span>
            </div>
            <button
              type="button"
              onClick={() => setShowBotForm((v) => !v)}
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700 px-2.5 py-1 rounded-lg bg-white border border-slate-200 cursor-pointer"
            >
              {showBotForm ? '收起配置' : '配置 / 修改机器人'}
            </button>
          </div>

          {showBotForm && (
            <div className="space-y-3 pt-2 border-t border-slate-200/80">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {/* 飞书 */}
                <div className="rounded-xl bg-white border border-slate-200 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-800">飞书群机器人</span>
                    {sec.has_feishu_webhook && (
                      <button
                        type="button"
                        onClick={() => saveBotSecretsMutation.mutate({ clear_feishu: true })}
                        className="inline-flex items-center gap-1 text-[11px] text-rose-500 hover:text-rose-600 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" />
                        清空后台配置
                      </button>
                    )}
                  </div>
                  <input
                    type="password"
                    autoComplete="off"
                    value={botForm.feishu_webhook_url}
                    onChange={(e) => setBotForm({ ...botForm, feishu_webhook_url: e.target.value })}
                    placeholder={
                      sec.has_feishu_webhook
                        ? `已配置 (${sec.feishu_webhook_masked})，留空保持不变`
                        : '飞书 Webhook URL (https://open.feishu.cn/...)'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                  <input
                    type="password"
                    autoComplete="off"
                    value={botForm.feishu_secret}
                    onChange={(e) => setBotForm({ ...botForm, feishu_secret: e.target.value })}
                    placeholder={
                      sec.has_feishu_secret
                        ? '已配置签名密钥，留空保持不变'
                        : '可选：飞书签名校验密钥（如未开启可留空）'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                </div>

                {/* 企业微信 */}
                <div className="rounded-xl bg-white border border-slate-200 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-800">企业微信群机器人</span>
                    {sec.has_wecom_webhook && (
                      <button
                        type="button"
                        onClick={() => saveBotSecretsMutation.mutate({ clear_wecom: true })}
                        className="inline-flex items-center gap-1 text-[11px] text-rose-500 hover:text-rose-600 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" />
                        清空后台配置
                      </button>
                    )}
                  </div>
                  <input
                    type="password"
                    autoComplete="off"
                    value={botForm.wecom_webhook_url}
                    onChange={(e) => setBotForm({ ...botForm, wecom_webhook_url: e.target.value })}
                    placeholder={
                      sec.has_wecom_webhook
                        ? `已配置 (${sec.wecom_webhook_masked})，留空保持不变`
                        : '企微 Webhook URL (https://qyapi.weixin.qq.com/...)'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                </div>

                {/* 钉钉 */}
                <div className="rounded-xl bg-white border border-slate-200 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-800">钉钉群机器人</span>
                    {sec.has_dingtalk_webhook && (
                      <button
                        type="button"
                        onClick={() => saveBotSecretsMutation.mutate({ clear_dingtalk: true })}
                        className="inline-flex items-center gap-1 text-[11px] text-rose-500 hover:text-rose-600 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" />
                        清空后台配置
                      </button>
                    )}
                  </div>
                  <input
                    type="password"
                    autoComplete="off"
                    value={botForm.dingtalk_webhook_url}
                    onChange={(e) =>
                      setBotForm({ ...botForm, dingtalk_webhook_url: e.target.value })
                    }
                    placeholder={
                      sec.has_dingtalk_webhook
                        ? `已配置 (${sec.dingtalk_webhook_masked})，留空保持不变`
                        : '钉钉 Webhook URL (https://oapi.dingtalk.com/...)'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                  <input
                    type="password"
                    autoComplete="off"
                    value={botForm.dingtalk_secret}
                    onChange={(e) => setBotForm({ ...botForm, dingtalk_secret: e.target.value })}
                    placeholder={
                      sec.has_dingtalk_secret
                        ? '已配置加签密钥，留空保持不变'
                        : '可选：钉钉加签密钥 (SEC...)'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                </div>

                {/* Telegram */}
                <div className="rounded-xl bg-white border border-slate-200 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-800">Telegram Bot</span>
                    {sec.has_telegram_bot && (
                      <button
                        type="button"
                        onClick={() => saveBotSecretsMutation.mutate({ clear_telegram: true })}
                        className="inline-flex items-center gap-1 text-[11px] text-rose-500 hover:text-rose-600 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" />
                        清空后台配置
                      </button>
                    )}
                  </div>
                  <input
                    type="password"
                    autoComplete="off"
                    value={botForm.telegram_bot_token}
                    onChange={(e) => setBotForm({ ...botForm, telegram_bot_token: e.target.value })}
                    placeholder={
                      sec.has_telegram_bot
                        ? '已配置 Bot Token，留空保持不变'
                        : 'Telegram Bot Token (123456:ABC...)'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                  <input
                    type="text"
                    autoComplete="off"
                    value={botForm.telegram_chat_id}
                    onChange={(e) => setBotForm({ ...botForm, telegram_chat_id: e.target.value })}
                    placeholder={
                      sec.telegram_chat_id_masked
                        ? `已配置 (${sec.telegram_chat_id_masked})，留空保持不变`
                        : 'Telegram Chat ID'
                    }
                    className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 focus:outline-none focus:border-indigo-400"
                  />
                </div>
              </div>

              {botMessage && (
                <div className="text-xs px-3 py-2 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700">
                  {botMessage}
                </div>
              )}
              {botError && (
                <div className="text-xs px-3 py-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-700">
                  {botError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  disabled={saveBotSecretsMutation.isPending}
                  onClick={() => saveBotSecretsMutation.mutate(botForm)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-60 cursor-pointer"
                >
                  {saveBotSecretsMutation.isPending ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Save className="w-3.5 h-3.5" />
                  )}
                  保存机器人凭证（免重启生效）
                </button>
              </div>
            </div>
          )}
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

          {/* Reddit 需求信号雷达（明牌发单 + 垂类痛点 + 求工具/微SaaS行业池） */}
          <div
            className={`md:col-span-2 rounded-xl border p-4 space-y-3 transition-colors ${
              draft.sources.reddit?.enabled
                ? 'border-indigo-300 bg-indigo-50/20'
                : 'border-slate-200 bg-slate-50/40'
            }`}
          >
            <label className="flex items-start justify-between gap-2 cursor-pointer">
              <div>
                <div className="text-xs font-semibold text-slate-900">
                  Reddit 需求信号 + 垂类微 SaaS 灵感挖掘（主动拓客）
                </div>
                <div className="text-[11px] mt-0.5 text-emerald-600">
                  OAuth2 / Arctic Shift（含连续 500 熔断）· 自动路由 community-outreach 破冰 Skill · 国内无代理推荐配合邮箱 IMAP + F5Bot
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

            {/* 子功能控制开关 */}
            <div className="flex flex-wrap items-center gap-4 pt-2 border-t border-slate-200/70">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={!draft.sources.reddit?.enabled}
                  checked={draft.sources.reddit?.enable_global_search ?? true}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        reddit: {
                          ...draft.sources.reddit,
                          enable_global_search: e.target.checked,
                        },
                      },
                    })
                  }
                  className="w-3.5 h-3.5 accent-indigo-600"
                />
                <span className="text-[11px] font-medium text-slate-700">
                  启用「求工具 / 微 SaaS」垂直行业池挖掘
                </span>
              </label>

              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  disabled={
                    !draft.sources.reddit?.enabled ||
                    !(draft.sources.reddit?.enable_global_search ?? true)
                  }
                  checked={draft.sources.reddit?.enable_reddit_com_global_search ?? false}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        reddit: {
                          ...draft.sources.reddit,
                          enable_reddit_com_global_search: e.target.checked,
                        },
                      },
                    })
                  }
                  className="w-3.5 h-3.5 accent-indigo-600"
                />
                <span className="text-[11px] font-medium text-slate-700">
                  启用 reddit.com 全站检索（需代理或 OAuth2，国内直连保持关闭）
                </span>
              </label>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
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

              <label className="md:col-span-2 space-y-1">
                <span className="text-[11px] text-slate-500">
                  垂直行业板块池（tool_request_subreddits，英文逗号分隔，无需写 r/）
                </span>
                <input
                  type="text"
                  disabled={
                    !draft.sources.reddit?.enabled ||
                    !(draft.sources.reddit?.enable_global_search ?? true)
                  }
                  value={(draft.sources.reddit?.tool_request_subreddits || []).join(', ')}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      sources: {
                        ...draft.sources,
                        reddit: {
                          ...draft.sources.reddit,
                          tool_request_subreddits: e.target.value
                            .split(/[,，\n]+/)
                            .map((s) => s.trim().replace(/^r\//i, ''))
                            .filter(Boolean),
                        },
                      },
                    })
                  }
                  placeholder="SomebodyMakeThis, TattooArtists, photography, EtsySellers, Bookkeeping, excel"
                  className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white disabled:opacity-50"
                />
              </label>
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

