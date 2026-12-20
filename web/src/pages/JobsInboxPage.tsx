import React, { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Calendar,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Globe,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';
import { ImportJobModal } from '../components/ImportJobModal';
import { BID_STATUS_META, formatUtc8DateTime, type BidStatus, type JobItem } from '../types/api';

interface JobsInboxPageProps {
  availableSkills: string[];
  activeSkill?: string;
  dateFilter: string | null;
  initialTab?: 'inbox' | 'all';
  onDateFilterChange: (dateStr: string | null) => void;
  onSelectJob: (jobId: number) => void;
}

const TABS = [
  { key: 'inbox', label: '🔥 待处理高分单' },
  { key: 'proactive', label: '💡 主动拓客信号' },
  { key: 'notified', label: '已推送' },
  { key: 'active_bids', label: '已投递跟进' },
  { key: 'all', label: '全部项目' },
] as const;

export const JobsInboxPage: React.FC<JobsInboxPageProps> = ({
  availableSkills,
  activeSkill,
  dateFilter,
  initialTab = 'inbox',
  onDateFilterChange,
  onSelectJob,
}) => {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<string>(initialTab);
  const [searchInput, setSearchInput] = useState('');
  const [platform, setPlatform] = useState('');
  const [skillFilter, setSkillFilter] = useState('');
  const [sortBy, setSortBy] = useState<'score_desc' | 'published_desc'>('score_desc');
  const [page, setPage] = useState(1);
  const [manualRefreshing, setManualRefreshing] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState('');
  const [showImportModal, setShowImportModal] = useState(false);
  const pageSize = 20;

  useEffect(() => {
    setTab(initialTab);
    setPage(1);
  }, [initialTab]);

  useEffect(() => {
    setPage(1);
  }, [dateFilter]);

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['jobs', { tab, searchInput, platform, skillFilter, dateFilter, sortBy, page }],
    queryFn: () =>
      bidscoutApi.listJobs({
        tab: tab === 'all' ? undefined : tab,
        q: searchInput.trim() || undefined,
        platform: platform || undefined,
        proposal_skill: skillFilter || undefined,
        start_date: dateFilter || undefined,
        end_date: dateFilter || undefined,
        sort_by: sortBy,
        page,
        page_size: pageSize,
      }),
  });

  const handleRefresh = async () => {
    if (manualRefreshing) return;
    setManualRefreshing(true);
    try {
      await Promise.all([
        refetch(),
        queryClient.invalidateQueries({ queryKey: ['analytics-overview'] }),
        new Promise((resolve) => setTimeout(resolve, 350)),
      ]);
      const nowStr = new Date().toLocaleTimeString('zh-CN', { hour12: false });
      setRefreshedAt(nowStr);
    } finally {
      setManualRefreshing(false);
    }
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / pageSize)) : 1;

  const renderJobCard = (job: JobItem) => {
    const bidMeta = BID_STATUS_META[(job.bid_status as BidStatus) || 'new'] || BID_STATUS_META.new;
    return (
      <div
        key={job.id}
        onClick={() => onSelectJob(job.id)}
        className="group rounded-2xl bg-white border border-slate-200/80 hover:border-indigo-300 hover:shadow-md transition-all p-4 cursor-pointer"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-1.5">
            {/* 标签行 */}
            <div className="flex items-center gap-1.5 flex-wrap">
              {job.match_score !== null && (
                <span
                  className={`text-xs font-bold px-2 py-0.5 rounded-md ${
                    job.match_score >= 85
                      ? 'bg-emerald-100 text-emerald-800'
                      : job.match_score >= 70
                        ? 'bg-indigo-100 text-indigo-800'
                        : 'bg-slate-100 text-slate-600'
                  }`}
                >
                  {job.match_score} 分
                </span>
              )}
              <span className="text-[11px] font-medium px-2 py-0.5 rounded-md bg-slate-100 text-slate-600">
                {job.platform}
              </span>
              {job.signal_type && job.signal_type !== 'job_board' && (
                <span className="text-[11px] font-medium px-2 py-0.5 rounded-md bg-amber-50 text-amber-700 border border-amber-200">
                  {job.signal_type === 'implicit_pain' ? '💡 痛点信号' : '💡 社区直招'}
                </span>
              )}
              <span
                className={`text-[11px] font-medium px-2 py-0.5 rounded-full border ${bidMeta.badgeClass}`}
              >
                {bidMeta.label}
              </span>
              {job.proposal_skill && (
                <span className="text-[11px] px-2 py-0.5 rounded-md bg-violet-50 text-violet-700 inline-flex items-center gap-1">
                  <Sparkles className="w-3 h-3" />
                  {job.proposal_skill}
                </span>
              )}
            </div>

            {/* 标题 */}
            <h3 className="text-sm sm:text-base font-semibold text-slate-900 group-hover:text-indigo-700 leading-snug line-clamp-2">
              {job.title}
            </h3>

            {/* 中文摘要 */}
            {job.summary_zh && (
              <p className="text-xs sm:text-sm text-slate-600 line-clamp-2 leading-relaxed">
                {job.summary_zh}
              </p>
            )}

            {/* 底部元信息 */}
            <div className="pt-1 flex items-center gap-x-3 gap-y-1 flex-wrap text-xs text-slate-500">
              <span className="font-semibold text-slate-800">
                {job.budget_text || '未标明预算'}
              </span>
              <span>已投 {job.bid_count ?? '未知'} 人</span>
              {job.client_country && (
                <span className="inline-flex items-center gap-1">
                  <Globe className="w-3.5 h-3.5 text-slate-400" />
                  {job.client_country}
                </span>
              )}
              {job.bid_amount && (
                <span className="text-indigo-600 font-medium">我方报价: {job.bid_amount}</span>
              )}
            </div>

            {/* 时间信息：项目源发布时间与本地采集保存时间（UTC+8） */}
            <div className="flex items-center gap-x-4 gap-y-1 flex-wrap text-[11px] text-slate-400">
              <span className="inline-flex items-center gap-1">
                <Clock className="w-3 h-3" />
                源发布：{formatUtc8DateTime(job.published_at)}
              </span>
              <span>本地采集：{formatUtc8DateTime(job.created_at)}</span>
            </div>
          </div>

          {/* 右侧外链按钮 */}
          <a
            href={job.url}
            target="_blank"
            rel="noreferrer"
            onClick={(e) => e.stopPropagation()}
            title="打开原项目页面"
            className="shrink-0 p-2 rounded-lg text-slate-400 hover:text-indigo-600 hover:bg-indigo-50"
          >
            <ExternalLink className="w-4 h-4" />
          </a>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
            接单工作台
          </h1>
          <p className="text-sm text-slate-500">
            点击任意项目展开详情抽屉，一键复制英文提案、切换 Skill 重写或更新跟进状态
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap self-start">
          {data && (
            <span className="text-xs font-medium text-slate-500 bg-white border border-slate-200 px-3 py-1.5 rounded-full">
              共 {data.total} 条匹配记录
            </span>
          )}
          <button
            type="button"
            onClick={() => setShowImportModal(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 cursor-pointer shadow-2xs"
          >
            <Plus className="w-3.5 h-3.5" />
            快速导入
          </button>
          <button
            type="button"
            onClick={handleRefresh}
            disabled={manualRefreshing || isFetching}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 hover:border-slate-300 disabled:opacity-60 cursor-pointer shadow-2xs"
          >
            <RefreshCw
              className={`w-3.5 h-3.5 ${manualRefreshing || isFetching ? 'animate-spin text-indigo-600' : ''}`}
            />
            {manualRefreshing || isFetching ? '刷新中...' : '刷新'}
          </button>
          {refreshedAt && !manualRefreshing && (
            <span className="inline-flex items-center gap-1 text-[11px] text-emerald-600 font-medium">
              <Check className="w-3.5 h-3.5" />
              已刷新 {refreshedAt}
            </span>
          )}
        </div>
      </div>

      {/* 快捷视角 Tabs */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => {
              setTab(t.key);
              if (
                t.key !== 'proactive' &&
                ['reddit', 'hackernews', 'github_issues', 'xiaohongshu'].includes(platform)
              ) {
                setPlatform('');
              }
              setPage(1);
            }}
            className={`px-3.5 py-1.5 rounded-xl text-xs sm:text-sm font-medium shrink-0 transition-colors cursor-pointer ${
              tab === t.key
                ? 'bg-slate-900 text-white shadow-xs'
                : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-100'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* 主动拓客信号独立视角引导与渠道快捷切换 */}
      {tab === 'proactive' && (
        <div className="rounded-2xl bg-amber-50/80 border border-amber-200/80 px-4 py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5">
          <div className="space-y-0.5">
            <div className="text-xs font-semibold text-amber-900 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-amber-600" />
              主动拓客信号独立视角（自动路由 community-outreach 破冰文案）
            </div>
            <p className="text-[11px] text-amber-800/80">
              覆盖社区明牌直招与隐性痛点求助：建议先在评论区给出免费排查方向建立信任，再轻私信转化。
            </p>
          </div>
          <div className="flex items-center gap-1.5 flex-wrap shrink-0">
            {[
              { key: '', label: '全部渠道' },
              { key: 'reddit', label: 'Reddit' },
              { key: 'hackernews', label: 'Hacker News' },
              { key: 'github_issues', label: 'GitHub Issues' },
              { key: 'xiaohongshu', label: '小红书' },
            ].map((ch) => (
              <button
                key={ch.key || 'all'}
                type="button"
                onClick={() => {
                  setPlatform(ch.key);
                  setPage(1);
                }}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold transition-colors cursor-pointer ${
                  platform === ch.key
                    ? 'bg-amber-600 text-white shadow-2xs'
                    : 'bg-white text-amber-900 border border-amber-200 hover:bg-amber-100/70'
                }`}
              >
                {ch.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 搜索与筛选栏 */}
      <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
        <div className="sm:col-span-4 relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchInput}
            onChange={(e) => {
              setSearchInput(e.target.value);
              setPage(1);
            }}
            placeholder="搜索标题、中文摘要、技能或客户国家..."
            className="w-full pl-9 pr-3 py-2 text-sm rounded-xl border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
          />
        </div>
        <select
          value={platform}
          onChange={(e) => {
            setPlatform(e.target.value);
            setPage(1);
          }}
          className="sm:col-span-2 px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white text-slate-700"
        >
          <option value="">全部平台</option>
          <option value="freelancer">Freelancer</option>
          <option value="upwork">Upwork (导入)</option>
          <option value="upwork_email">Upwork Email</option>
          <option value="yuanjisong">猿急送</option>
          <option value="eleduck">电鸭社区</option>
          <option value="v2ex">V2EX</option>
          <option value="hackernews">Hacker News</option>
          <option value="reddit">Reddit</option>
          <option value="github_issues">GitHub Issues</option>
          <option value="xiaohongshu">小红书</option>
        </select>
        <select
          value={skillFilter}
          onChange={(e) => {
            setSkillFilter(e.target.value);
            setPage(1);
          }}
          className="sm:col-span-2 px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white text-slate-700"
        >
          <option value="">全部 Skill</option>
          {availableSkills.map((sk) => (
            <option key={sk} value={sk}>
              {sk}
            </option>
          ))}
        </select>
        <select
          aria-label="排序方式"
          value={sortBy}
          onChange={(e) => {
            setSortBy(e.target.value as 'score_desc' | 'published_desc');
            setPage(1);
          }}
          className="sm:col-span-2 px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white text-slate-700"
        >
          <option value="score_desc">按分数倒序</option>
          <option value="published_desc">按源发布时间倒序</option>
        </select>
        <div className="sm:col-span-2 relative flex items-center">
          <input
            type="date"
            aria-label="按日期筛选"
            value={dateFilter || ''}
            onChange={(e) => {
              onDateFilterChange(e.target.value || null);
              setPage(1);
            }}
            className="w-full px-2.5 py-2 text-xs sm:text-sm rounded-xl border border-slate-200 bg-white text-slate-700"
          />
        </div>
      </div>

      {dateFilter && (
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
            <Calendar className="w-3.5 h-3.5" />
            仅看 {dateFilter} (UTC+8) 项目
            <button
              type="button"
              onClick={() => onDateFilterChange(null)}
              className="ml-0.5 hover:text-indigo-900 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </span>
        </div>
      )}

      {/* 列表内容 */}
      {isLoading ? (
        <div className="py-16 flex items-center justify-center text-slate-400 gap-2">
          <Loader2 className="w-5 h-5 animate-spin" />
          加载项目中...
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-2xl bg-white border border-slate-200/80 py-16 text-center space-y-2">
          <p className="text-sm font-medium text-slate-600">当前筛选条件下暂无项目</p>
          <p className="text-xs text-slate-400">
            可切换到「全部项目」查看历史采集记录，或启动雷达采集新项目
          </p>
        </div>
      ) : (
        <div className="space-y-2.5">{data.items.map(renderJobCard)}</div>
      )}

      {/* 分页器 */}
      {data && data.total > pageSize && (
        <div className="flex items-center justify-between pt-2">
          <span className="text-xs text-slate-500">
            第 {page} / {totalPages} 页
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 disabled:opacity-40 cursor-pointer"
            >
              <ChevronLeft className="w-4 h-4" />
              上一页
            </button>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 disabled:opacity-40 cursor-pointer"
            >
              下一页
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
      {/* 快速导入外部平台项目弹窗 */}
      <ImportJobModal
        open={showImportModal}
        availableSkills={availableSkills}
        defaultSkill={activeSkill}
        onClose={() => setShowImportModal(false)}
        onImported={(createdJob) => onSelectJob(createdJob.id)}
      />
    </div>
  );
};

