import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Check,
  Copy,
  ExternalLink,
  Globe,
  Loader2,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';
import { BID_STATUS_META, formatUtc8DateTime, type BidStatus } from '../types/api';

interface JobDetailDrawerProps {
  jobId: number | null;
  availableSkills: string[];
  onClose: () => void;
}

const BID_STATUS_ORDER: BidStatus[] = [
  'new',
  'bid_sent',
  'replied',
  'interviewing',
  'won',
  'lost',
  'ignored',
];

export const JobDetailDrawer: React.FC<JobDetailDrawerProps> = ({
  jobId,
  availableSkills,
  onClose,
}) => {
  const queryClient = useQueryClient();
  const [selectedVariantId, setSelectedVariantId] = useState<number | 'primary'>('primary');
  const [proposalDraft, setProposalDraft] = useState('');
  const [copied, setCopied] = useState(false);
  const [rewriteSkill, setRewriteSkill] = useState('');
  const [bidStatus, setBidStatus] = useState<BidStatus>('new');
  const [bidAmount, setBidAmount] = useState('');
  const [bidNotes, setBidNotes] = useState('');
  const [saveToast, setSaveToast] = useState('');
  const [showRawDesc, setShowRawDesc] = useState(false);

  const { data: job, isLoading } = useQuery({
    queryKey: ['job-detail', jobId],
    queryFn: () => bidscoutApi.getJobDetail(jobId!),
    enabled: jobId !== null,
  });

  useEffect(() => {
    if (jobId === null) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [jobId, onClose]);

  useEffect(() => {
    if (!job) return;
    setSelectedVariantId('primary');
    setProposalDraft(job.proposal_en || '');
    setBidStatus((job.bid_status as BidStatus) || 'new');
    setBidAmount(job.bid_amount || '');
    setBidNotes(job.bid_notes || '');
    setShowRawDesc(false);
    if (availableSkills.length > 0 && !rewriteSkill) {
      const alt = availableSkills.find((s) => s !== job.proposal_skill) || availableSkills[0];
      setRewriteSkill(alt);
    }
  }, [job, availableSkills]);

  const bidMutation = useMutation({
    mutationFn: () =>
      bidscoutApi.updateBid(jobId!, {
        bid_status: bidStatus,
        bid_amount: bidAmount.trim() || undefined,
        bid_notes: bidNotes.trim() || undefined,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['job-detail', jobId] });
      queryClient.invalidateQueries({ queryKey: ['jobs'] });
      queryClient.invalidateQueries({ queryKey: ['analytics-overview'] });
      setSaveToast('已保存跟进状态');
      setTimeout(() => setSaveToast(''), 2000);
    },
  });

  const rewriteMutation = useMutation({
    mutationFn: () =>
      bidscoutApi.rewriteProposal(jobId!, {
        proposal_skill: rewriteSkill,
        apply_to_job: true,
      }),
    onSuccess: (variant) => {
      queryClient.invalidateQueries({ queryKey: ['job-detail', jobId] });
      queryClient.invalidateQueries({ queryKey: ['jobs'] });
      queryClient.invalidateQueries({ queryKey: ['analytics-overview'] });
      setSelectedVariantId(variant.id);
      setProposalDraft(variant.proposal_en);
    },
  });

  if (jobId === null) return null;

  const activeVariant =
    selectedVariantId === 'primary'
      ? null
      : job?.variants.find((v) => v.id === selectedVariantId) || null;

  const displayedTranslation = activeVariant
    ? activeVariant.proposal_translation
    : job?.proposal_translation || job?.proposal_zh || '';

  const displayedSkill = activeVariant
    ? activeVariant.skill_name
    : job?.proposal_skill || '未标注';

  const handleCopy = async () => {
    if (!proposalDraft.trim()) return;
    await navigator.clipboard.writeText(proposalDraft);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      {/* 遮罩层 */}
      <div
        className="fixed inset-0 bg-slate-950/40 backdrop-blur-[2px]"
        onClick={onClose}
      />

      {/* 抽屉主体（桌面右侧滑出，手机端全屏铺满） */}
      <div className="relative z-10 w-full md:max-w-2xl bg-white h-full shadow-2xl flex flex-col">
        {/* 顶部标题栏 */}
        <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-slate-200 bg-slate-50/80">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap mb-1">
              {job?.match_score !== null && job?.match_score !== undefined && (
                <span
                  className={`text-xs font-bold px-2 py-0.5 rounded-md ${
                    job.match_score >= 85
                      ? 'bg-emerald-100 text-emerald-800'
                      : job.match_score >= 70
                        ? 'bg-indigo-100 text-indigo-800'
                        : 'bg-slate-200 text-slate-700'
                  }`}
                >
                  AI {job.match_score} 分
                </span>
              )}
              <span className="text-xs px-2 py-0.5 rounded-md bg-slate-200/80 text-slate-700 font-medium">
                {job?.platform || '...'}
              </span>
              {job?.signal_type && job.signal_type !== 'job_board' && (
                <span className="text-xs px-2 py-0.5 rounded-md bg-amber-100 text-amber-800 font-semibold">
                  {job.signal_type === 'explicit_hiring' ? '💡 明牌发单' : '🔍 隐性痛点'}
                </span>
              )}
              {job?.client_country && (
                <span className="text-xs text-slate-500 flex items-center gap-1">
                  <Globe className="w-3.5 h-3.5" />
                  {job.client_country}
                </span>
              )}
            </div>
            <h2 className="text-base font-semibold text-slate-900 leading-snug">
              {job?.title || '加载中...'}
            </h2>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 中部滚动内容区 */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
          {isLoading || !job ? (
            <div className="py-16 flex items-center justify-center text-slate-400 gap-2">
              <Loader2 className="w-5 h-5 animate-spin" />
              正在加载项目详情...
            </div>
          ) : (
            <>
              {/* 主动拓客信号破冰策略提示 */}
              {job.signal_type && job.signal_type !== 'job_board' && (
                <div className="rounded-xl bg-amber-50 border border-amber-200/80 p-3 text-xs text-amber-900 space-y-1">
                  <div className="font-semibold">
                    💡 社区主动破冰策略（Value-First · 零推销感）
                  </div>
                  <p className="text-amber-800/90 leading-relaxed">
                    {job.signal_type === 'explicit_hiring'
                      ? '对方已在社区明确招人：直接回应核心技术点 + 1 个真实量化案例 + 轻提问收尾，避免发外包平台模板信。'
                      : '属于隐性痛点/定制需求：建议先在原帖/Issue 评论区给出 2 步免费排查或落地方案建立信任，再轻私信附同类案例。'}
                  </p>
                </div>
              )}

              {/* 元信息卡片 */}
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-xs">
                <div className="rounded-lg bg-slate-50 border border-slate-200/80 p-2.5">
                  <div className="text-slate-400 mb-0.5">预算范围</div>
                  <div className="font-semibold text-slate-800">
                    {job.budget_text || '未标明预算'}
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 border border-slate-200/80 p-2.5">
                  <div className="text-slate-400 mb-0.5">竞争与付款</div>
                  <div className="font-semibold text-slate-800">
                    已投 {job.bid_count ?? '未知'} 人 ·{' '}
                    {job.payment_verified === true
                      ? '已验证'
                      : job.payment_verified === false
                        ? '未验证'
                        : '未知'}
                  </div>
                </div>
                <div className="col-span-2 sm:col-span-1 rounded-lg bg-slate-50 border border-slate-200/80 p-2.5 flex items-center justify-between">
                  <div>
                    <div className="text-slate-400 mb-0.5">直达平台</div>
                    <a
                      href={job.url}
                      target="_blank"
                      rel="noreferrer"
                      className="font-semibold text-indigo-600 hover:text-indigo-700 inline-flex items-center gap-1"
                    >
                      去原页面投标
                      <ExternalLink className="w-3.5 h-3.5" />
                    </a>
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 border border-slate-200/80 p-2.5">
                  <div className="text-slate-400 mb-0.5">源发布时间 (UTC+8)</div>
                  <div className="font-medium text-slate-700">
                    {formatUtc8DateTime(job.published_at)}
                  </div>
                </div>
                <div className="col-span-1 sm:col-span-2 rounded-lg bg-slate-50 border border-slate-200/80 p-2.5">
                  <div className="text-slate-400 mb-0.5">本地采集保存时间 (UTC+8)</div>
                  <div className="font-medium text-slate-700">
                    {formatUtc8DateTime(job.created_at)}
                  </div>
                </div>
              </div>

              {/* 中文摘要与风险提示 */}
              {job.summary_zh && (
                <div className="rounded-xl bg-indigo-50/60 border border-indigo-100 p-3.5 space-y-2">
                  <div className="text-xs font-semibold text-indigo-900">📝 中文核心需求摘要</div>
                  <p className="text-sm text-slate-700 leading-relaxed">{job.summary_zh}</p>
                  {job.risk_flags.length > 0 && (
                    <div className="pt-1 flex items-start gap-1.5 text-xs text-amber-800 bg-amber-50 border border-amber-200/80 rounded-lg p-2">
                      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
                      <span>风险提示：{job.risk_flags.join('；')}</span>
                    </div>
                  )}
                </div>
              )}

              {/* 技能标签 */}
              {job.skills.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {job.skills.map((sk) => (
                    <span
                      key={sk}
                      className="text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200"
                    >
                      {sk}
                    </span>
                  ))}
                </div>
              )}

              {/* 原始需求折叠区 */}
              {job.description && (
                <div className="border border-slate-200 rounded-xl overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setShowRawDesc((v) => !v)}
                    className="w-full px-3.5 py-2.5 text-left text-xs font-medium text-slate-600 bg-slate-50 hover:bg-slate-100 flex items-center justify-between cursor-pointer"
                  >
                    <span>查看原始需求正文</span>
                    <span>{showRawDesc ? '收起' : '展开'}</span>
                  </button>
                  {showRawDesc && (
                    <div className="p-3.5 text-xs text-slate-600 whitespace-pre-wrap leading-relaxed max-h-56 overflow-y-auto bg-white">
                      {job.description}
                    </div>
                  )}
                </div>
              )}

              {/* 提案工作区 & 多 Skill 对比 */}
              <div className="rounded-xl border border-slate-200 bg-white overflow-hidden shadow-xs">
                <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-slate-800">✉️ 英文提案草稿</span>
                    <span className="text-[11px] px-2 py-0.5 rounded-md bg-indigo-100 text-indigo-700 font-medium">
                      Skill: {displayedSkill}
                    </span>
                  </div>

                  {/* 一键切换其他 Skill 重写对比 */}
                  {availableSkills.length > 0 && (
                    <div className="flex items-center gap-1.5">
                      <select
                        value={rewriteSkill}
                        onChange={(e) => setRewriteSkill(e.target.value)}
                        className="text-xs border border-slate-300 rounded-lg px-2 py-1 bg-white text-slate-700"
                      >
                        {availableSkills.map((sk) => (
                          <option key={sk} value={sk}>
                            {sk}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={rewriteMutation.isPending || !rewriteSkill}
                        onClick={() => rewriteMutation.mutate()}
                        className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded-lg bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
                      >
                        {rewriteMutation.isPending ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="w-3.5 h-3.5" />
                        )}
                        用此 Skill 重写
                      </button>
                    </div>
                  )}
                </div>

                {rewriteMutation.isError && (
                  <div className="px-4 py-2 text-xs text-rose-700 bg-rose-50 border-b border-rose-200">
                    重写失败：{(rewriteMutation.error as Error).message}
                  </div>
                )}

                {/* 多版本 Skill 历史对比切换 Tab */}
                {job.variants.length > 0 && (
                  <div className="px-4 py-2 bg-slate-50/50 border-b border-slate-200 flex items-center flex-wrap gap-1.5">
                    <span className="text-[11px] text-slate-400 shrink-0">历史版本：</span>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedVariantId('primary');
                        setProposalDraft(job.proposal_en || '');
                      }}
                      className={`text-xs px-2 py-0.5 rounded-md shrink-0 cursor-pointer ${
                        selectedVariantId === 'primary'
                          ? 'bg-indigo-600 text-white'
                          : 'bg-slate-200/80 text-slate-600 hover:bg-slate-200'
                      }`}
                    >
                      当前主稿
                    </button>
                    {job.variants.map((v) => (
                      <button
                        key={v.id}
                        type="button"
                        onClick={() => {
                          setSelectedVariantId(v.id);
                          setProposalDraft(v.proposal_en);
                        }}
                        className={`text-xs px-2 py-0.5 rounded-md shrink-0 cursor-pointer ${
                          selectedVariantId === v.id
                            ? 'bg-indigo-600 text-white'
                            : 'bg-slate-200/80 text-slate-600 hover:bg-slate-200'
                        }`}
                      >
                        {v.skill_name} #{v.id}
                      </button>
                    ))}
                  </div>
                )}

                <div className="p-4 space-y-3">
                  <textarea
                    value={proposalDraft}
                    onChange={(e) => setProposalDraft(e.target.value)}
                    rows={7}
                    placeholder="该项目暂无 AI 生成的英文提案，可点击上方『用此 Skill 重写』即时生成。"
                    className="w-full text-sm text-slate-800 leading-relaxed rounded-lg border border-slate-200 p-3 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 focus:border-indigo-400"
                  />

                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="text-xs text-slate-400">
                      {proposalDraft.length} 字符 · 支持直接微调后复制
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={handleCopy}
                        disabled={!proposalDraft.trim()}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-40 cursor-pointer"
                      >
                        {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                        {copied ? '已复制英文提案' : '一键复制英文提案'}
                      </button>
                      <a
                        href={job.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-300 text-slate-700 hover:bg-slate-50"
                      >
                        打开原单
                        <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    </div>
                  </div>

                  {/* 对应译文 */}
                  {displayedTranslation && (
                    <div className="mt-2 pt-3 border-t border-slate-100">
                      <div className="text-xs font-semibold text-slate-500 mb-1.5">
                        🌐 提案完整译文对照
                      </div>
                      <p className="text-sm text-slate-600 whitespace-pre-wrap leading-relaxed bg-slate-50 rounded-lg p-3 border border-slate-100">
                        {displayedTranslation}
                      </p>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </div>

        {/* 底部固定：投标跟进 CRM 操作栏 */}
        {job && (
          <div className="border-t border-slate-200 bg-slate-50 px-5 py-3.5 space-y-2.5 safe-bottom">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-700">📌 投标跟进状态</span>
              {saveToast && (
                <span className="text-xs font-medium text-emerald-600 flex items-center gap-1">
                  <Check className="w-3.5 h-3.5" />
                  {saveToast}
                </span>
              )}
            </div>

            <div className="flex flex-wrap gap-1.5">
              {BID_STATUS_ORDER.map((st) => {
                const meta = BID_STATUS_META[st];
                const active = bidStatus === st;
                return (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setBidStatus(st)}
                    className={`text-xs px-2.5 py-1 rounded-full border font-medium transition-all cursor-pointer ${
                      active
                        ? 'bg-slate-900 text-white border-slate-900 shadow-xs'
                        : 'bg-white text-slate-600 border-slate-200 hover:border-slate-300'
                    }`}
                  >
                    {meta.label}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                value={bidAmount}
                onChange={(e) => setBidAmount(e.target.value)}
                placeholder="报价（如 USD 350）"
                className="sm:w-36 text-xs px-3 py-1.5 rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-indigo-500"
              />
              <input
                type="text"
                value={bidNotes}
                onChange={(e) => setBidNotes(e.target.value)}
                placeholder="沟通备注 / 复盘记录..."
                className="flex-1 text-xs px-3 py-1.5 rounded-lg border border-slate-300 bg-white focus:outline-none focus:border-indigo-500"
              />
              <button
                type="button"
                disabled={bidMutation.isPending}
                onClick={() => bidMutation.mutate()}
                className="inline-flex items-center justify-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer shrink-0"
              >
                {bidMutation.isPending ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="w-3.5 h-3.5" />
                )}
                保存跟进
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

