import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowRight,
  Award,
  BarChart2,
  Calendar,
  Cpu,
  Flame,
  Globe,
  Inbox,
  Loader2,
  Send,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import { bidscoutApi, type AnalyticsQueryParams } from '../api/client';

type RangePreset = 'today' | 'yesterday' | '7d' | '30d' | 'all';

const RANGE_OPTIONS: Array<{ key: RangePreset; label: string }> = [
  { key: 'today', label: '今日' },
  { key: 'yesterday', label: '昨日' },
  { key: '7d', label: '近 7 天' },
  { key: '30d', label: '近 30 天' },
  { key: 'all', label: '全部历史' },
];

function renderDeltaBadge(current: number, previous: number | undefined, isRate = false) {
  if (previous === undefined) return null;
  if (isRate) {
    const diff = Number((current - previous).toFixed(1));
    if (diff === 0) {
      return <span className="text-[11px] text-slate-400">较上期持平</span>;
    }
    return (
      <span
        className={`text-[11px] font-medium ${diff > 0 ? 'text-emerald-600' : 'text-rose-600'}`}
      >
        较上期 {diff > 0 ? `+${diff}` : diff}pt
      </span>
    );
  }
  if (previous === 0) {
    return current > 0 ? (
      <span className="text-[11px] font-medium text-emerald-600">较上期 +{current}</span>
    ) : (
      <span className="text-[11px] text-slate-400">较上期持平</span>
    );
  }
  const pct = Math.round(((current - previous) / previous) * 100);
  if (pct === 0) {
    return <span className="text-[11px] text-slate-400">较上期持平</span>;
  }
  return (
    <span className={`text-[11px] font-medium ${pct > 0 ? 'text-emerald-600' : 'text-rose-600'}`}>
      较上期 {pct > 0 ? `+${pct}%` : `${pct}%`}
    </span>
  );
}

interface DashboardPageProps {
  onGoToInbox: (dateStr?: string) => void;
}

export const DashboardPage: React.FC<DashboardPageProps> = ({ onGoToInbox }) => {
  const [rangePreset, setRangePreset] = useState<RangePreset>('7d');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');

  const queryParams: AnalyticsQueryParams =
    customStart || customEnd
      ? { start_date: customStart || customEnd, end_date: customEnd || customStart }
      : { range: rangePreset };

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['analytics-overview', queryParams],
    queryFn: () => bidscoutApi.getAnalyticsOverview(queryParams),
    refetchInterval: 30_000,
  });

  const handleSelectPreset = (key: RangePreset) => {
    setRangePreset(key);
    setCustomStart('');
    setCustomEnd('');
  };

  if (isLoading) {
    return (
      <div className="py-20 flex items-center justify-center text-slate-400 gap-2">
        <Loader2 className="w-5 h-5 animate-spin" />
        加载数据概览中...
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="rounded-xl bg-rose-50 border border-rose-200 p-4 text-sm text-rose-700">
        无法获取统计数据：{(error as Error)?.message || '请确认后端服务已启动'}
      </div>
    );
  }

  const {
    period,
    kpi,
    previous_kpi,
    daily_trend,
    funnel,
    skill_comparison,
    top_skills,
    top_countries,
    ai_usage,
  } = data;
  const maxFunnel = Math.max(1, ...funnel.map((f) => f.count));
  const maxTrendTotal = Math.max(1, ...daily_trend.map((d) => d.total));
  const isCustomActive = Boolean(customStart || customEnd);

  return (
    <div className="space-y-6">
      {/* 顶部标题与快捷行动 */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
              数据概览
            </h1>
            <span className="text-xs font-medium px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-100">
              {period.label}
            </span>
          </div>
          <p className="text-sm text-slate-500 mt-0.5">
            按东八区自然日回溯历史采集趋势、转化漏斗与多 Skill 提案效果对比
          </p>
        </div>
        <button
          type="button"
          onClick={() => onGoToInbox()}
          className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 shadow-xs cursor-pointer shrink-0"
        >
          <Inbox className="w-4 h-4" />
          处理待投高分单（{kpi.inbox_pending}）
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {/* 全局时间维度切换栏（快捷分段 + 自定义日期区间） */}
      <div className="rounded-2xl bg-white border border-slate-200/80 p-3 sm:px-4 shadow-2xs flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 lg:pb-0">
          {RANGE_OPTIONS.map((opt) => {
            const active = !isCustomActive && rangePreset === opt.key;
            return (
              <button
                key={opt.key}
                type="button"
                onClick={() => handleSelectPreset(opt.key)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold shrink-0 transition-colors cursor-pointer ${
                  active
                    ? 'bg-slate-900 text-white shadow-2xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2 flex-wrap text-xs">
          <span className="inline-flex items-center gap-1 text-slate-500 font-medium">
            <Calendar className="w-3.5 h-3.5" />
            自定义日期：
          </span>
          <input
            type="date"
            aria-label="开始日期"
            value={customStart}
            onChange={(e) => setCustomStart(e.target.value)}
            className="px-2.5 py-1 rounded-lg border border-slate-200 bg-slate-50 text-slate-700 focus:outline-none focus:border-indigo-400"
          />
          <span className="text-slate-400">至</span>
          <input
            type="date"
            aria-label="结束日期"
            value={customEnd}
            onChange={(e) => setCustomEnd(e.target.value)}
            className="px-2.5 py-1 rounded-lg border border-slate-200 bg-slate-50 text-slate-700 focus:outline-none focus:border-indigo-400"
          />
          {isCustomActive && (
            <button
              type="button"
              onClick={() => handleSelectPreset('7d')}
              className="text-xs text-indigo-600 hover:text-indigo-800 font-medium px-1.5 cursor-pointer"
            >
              重置
            </button>
          )}
        </div>
      </div>

      {/* 4 张核心 KPI 卡片（带环比对照） */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
        <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>周期采集总量</span>
            <TrendingUp className="w-4 h-4 text-indigo-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{kpi.total_jobs}</div>
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">今日新增 {kpi.today_jobs}</span>
            {renderDeltaBadge(kpi.total_jobs, previous_kpi?.total_jobs)}
          </div>
        </div>

        <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>AI 推荐推送 / 待处理</span>
            <Inbox className="w-4 h-4 text-amber-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {kpi.notified}
            <span className="text-xs font-medium text-amber-600 ml-2">待投 {kpi.inbox_pending}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">精选推送量</span>
            {renderDeltaBadge(kpi.notified, previous_kpi?.notified)}
          </div>
        </div>

        <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>已投递 / 客户回复率</span>
            <Send className="w-4 h-4 text-blue-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {kpi.bid_sent}
            <span className="text-sm font-semibold text-blue-600 ml-2">{kpi.reply_rate}% 回复</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">回复 {kpi.replied} 单</span>
            {renderDeltaBadge(kpi.reply_rate, previous_kpi?.reply_rate, true)}
          </div>
        </div>

        <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>成功中标 / 中标率</span>
            <Award className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {kpi.won}
            <span className="text-sm font-semibold text-emerald-600 ml-2">{kpi.win_rate}%</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">成交转化</span>
            {renderDeltaBadge(kpi.won, previous_kpi?.won)}
          </div>
        </div>
      </div>

      {/* AI Token 消耗与两阶段省钱监控条 */}
      {ai_usage && (
        <div className="rounded-2xl bg-gradient-to-r from-slate-900 via-slate-800 to-indigo-950 text-white p-4 sm:px-5 shadow-xs">
          <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-xl bg-white/10 flex items-center justify-center shrink-0">
                <Cpu className="w-4 h-4 text-emerald-300" />
              </div>
              <div>
                <div className="text-sm font-semibold flex items-center gap-2 flex-wrap">
                  <span>AI Token 消耗与省钱监控</span>
                  <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-200 border border-emerald-400/20">
                    两阶段快筛已开启
                  </span>
                </div>
                <p className="text-[11px] text-slate-300 mt-0.5">
                  低分单跳过写提案，固定前缀最大化命中 Prompt Caching（费用按 DeepSeek-V3 参考价估算）
                </p>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 lg:gap-5 text-xs">
              <div>
                <div className="text-slate-400 text-[11px]">总消耗 Token</div>
                <div className="text-base font-bold mt-0.5">
                  {ai_usage.total_tokens.toLocaleString()}
                </div>
                <div className="text-[10px] text-slate-400">
                  入 {ai_usage.prompt_tokens.toLocaleString()} / 出 {ai_usage.completion_tokens.toLocaleString()}
                </div>
              </div>
              <div>
                <div className="text-slate-400 text-[11px]">前缀缓存命中率</div>
                <div className="text-base font-bold text-emerald-300 mt-0.5">
                  {ai_usage.cache_hit_rate}%
                </div>
                <div className="text-[10px] text-slate-400">
                  命中 {ai_usage.cache_hit_tokens.toLocaleString()} tok
                </div>
              </div>
              <div>
                <div className="text-slate-400 text-[11px]">已省提案调用</div>
                <div className="text-base font-bold text-amber-300 mt-0.5">
                  {ai_usage.saved_proposal_calls} 次
                </div>
                <div className="text-[10px] text-slate-400">
                  快筛 {ai_usage.screen_calls} / 精写 {ai_usage.proposal_calls}
                </div>
              </div>
              <div>
                <div className="text-slate-400 text-[11px]">参考估算费用</div>
                <div className="text-base font-bold text-sky-300 mt-0.5">
                  ¥{ai_usage.estimated_cost_cny.toFixed(4)}
                </div>
                <div className="text-[10px] text-slate-400">
                  共 {ai_usage.total_calls} 次调用
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 每日趋势图（支持点击某一天柱子直接下钻到接单工作台查看当日项目） */}
      {daily_trend.length > 0 && (
        <div className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <BarChart2 className="w-4 h-4 text-indigo-600" />
              <h2 className="text-sm font-semibold text-slate-900">每日采集与推送趋势</h2>
              <span className="text-xs text-slate-400">点击任意日期柱子可查看当日全部项目</span>
            </div>
            <div className="flex items-center gap-3 text-[11px] text-slate-500">
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-xs bg-indigo-200 inline-block" />
                采集总数
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-xs bg-indigo-600 inline-block" />
                AI 推荐推送
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-xs bg-emerald-500 inline-block" />
                已投递
              </span>
            </div>
          </div>

          <div className="overflow-x-auto pb-1">
            <div className="flex items-end gap-1.5 sm:gap-2 min-w-max h-44 pt-5 px-1">
              {daily_trend.map((day) => {
                const totalHeightPct =
                  day.total > 0 ? Math.max(8, Math.round((day.total / maxTrendTotal) * 100)) : 2;
                const notifiedHeightPct =
                  day.total > 0 && day.notified > 0
                    ? Math.max(8, Math.round((day.notified / day.total) * 100))
                    : 0;
                const shortDate = day.date.slice(5); // MM-DD
                return (
                  <button
                    key={day.date}
                    type="button"
                    onClick={() => onGoToInbox(day.date)}
                    title={`${day.date}｜采集 ${day.total}｜推送 ${day.notified}｜已投 ${day.bid_sent}｜回复 ${day.replied}（点击查看当日项目）`}
                    className="group flex flex-col items-center justify-end gap-1.5 w-9 sm:w-11 h-full cursor-pointer"
                  >
                    <span className="text-[10px] font-semibold text-slate-500 group-hover:text-indigo-700">
                      {day.total > 0 ? day.total : ''}
                    </span>
                    <div className="w-6 sm:w-7 flex-1 flex items-end">
                      <div
                        className={`w-full rounded-t-md transition-all relative overflow-hidden ${
                          day.total > 0
                            ? 'bg-indigo-200/90 group-hover:bg-indigo-300'
                            : 'bg-slate-100'
                        }`}
                        style={{ height: `${totalHeightPct}%` }}
                      >
                        {notifiedHeightPct > 0 && (
                          <div
                            className="absolute bottom-0 inset-x-0 bg-indigo-600/90 rounded-t-xs"
                            style={{ height: `${notifiedHeightPct}%` }}
                          />
                        )}
                      </div>
                    </div>
                    <div className="flex flex-col items-center">
                      <span className="text-[10px] text-slate-500 group-hover:text-slate-900 font-medium">
                        {shortDate}
                      </span>
                      {day.bid_sent > 0 ? (
                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 mt-0.5" />
                      ) : (
                        <span className="w-1.5 h-1.5 mt-0.5" />
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* 多 Skill A/B 效果对比表 */}
      <div className="rounded-2xl bg-white border border-slate-200/80 shadow-2xs overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-indigo-600" />
            <h2 className="text-sm font-semibold text-slate-900">竞标 Skill A/B 效果对比</h2>
          </div>
          <span className="text-xs text-slate-400">当前周期：{period.label}</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50/80 text-xs text-slate-500 uppercase">
              <tr>
                <th className="px-5 py-3 font-medium">Skill 名称</th>
                <th className="px-4 py-3 font-medium text-right">生成数</th>
                <th className="px-4 py-3 font-medium text-right">平均 AI 分</th>
                <th className="px-4 py-3 font-medium text-right">已投递</th>
                <th className="px-4 py-3 font-medium text-right">客户回复</th>
                <th className="px-4 py-3 font-medium text-right">回复率</th>
                <th className="px-5 py-3 font-medium text-right">中标数</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {skill_comparison.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-8 text-center text-xs text-slate-400">
                    该时间周期内暂无 AI 评分与提案数据，可切换上方时间范围查看历史记录。
                  </td>
                </tr>
              ) : (
                skill_comparison.map((row) => (
                  <tr key={row.skill_name} className="hover:bg-slate-50/60">
                    <td className="px-5 py-3 font-medium text-slate-800">{row.skill_name}</td>
                    <td className="px-4 py-3 text-right text-slate-600">{row.generated}</td>
                    <td className="px-4 py-3 text-right font-medium text-slate-700">{row.avg_score}</td>
                    <td className="px-4 py-3 text-right text-slate-600">{row.bid_sent}</td>
                    <td className="px-4 py-3 text-right text-slate-600">{row.replied}</td>
                    <td className="px-4 py-3 text-right">
                      <span
                        className={`inline-flex px-2 py-0.5 rounded-full text-xs font-semibold ${
                          row.reply_rate >= 20
                            ? 'bg-emerald-50 text-emerald-700'
                            : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {row.reply_rate}%
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right font-semibold text-emerald-700">
                      {row.won}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 底部两栏：转化漏斗 + 热门技能 & 客户地区 */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-3.5">
          <h2 className="text-sm font-semibold text-slate-900">全链路转化漏斗</h2>
          <div className="space-y-3">
            {funnel.map((stage) => {
              const pct = Math.max(4, Math.round((stage.count / maxFunnel) * 100));
              return (
                <div key={stage.stage} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-slate-700">{stage.stage}</span>
                    <span className="font-semibold text-slate-900">{stage.count}</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-indigo-500 transition-all duration-500"
                      style={{ width: `${stage.count === 0 ? 0 : pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="rounded-2xl bg-white border border-slate-200/80 p-5 shadow-2xs space-y-5">
          <div>
            <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-900 mb-3">
              <Flame className="w-4 h-4 text-orange-500" />
              高频官方技能 Top 15
            </div>
            <div className="flex flex-wrap gap-1.5">
              {top_skills.length === 0 ? (
                <span className="text-xs text-slate-400">该周期内暂无技能统计数据</span>
              ) : (
                top_skills.map((sk) => (
                  <span
                    key={sk.name}
                    className="inline-flex items-center gap-1 text-xs px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 border border-slate-200/80"
                  >
                    <span>{sk.name}</span>
                    <span className="text-[11px] font-semibold text-indigo-600">{sk.count}</span>
                  </span>
                ))
              )}
            </div>
          </div>

          <div className="pt-3 border-t border-slate-100">
            <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-900 mb-2.5">
              <Globe className="w-4 h-4 text-sky-500" />
              主要客户国家/地区
            </div>
            <div className="flex flex-wrap gap-2">
              {top_countries.length === 0 ? (
                <span className="text-xs text-slate-400">该周期内暂无地区数据</span>
              ) : (
                top_countries.map((c) => (
                  <span
                    key={c.name}
                    className="text-xs px-2.5 py-1 rounded-lg bg-sky-50 text-sky-800 border border-sky-100 font-medium"
                  >
                    {c.name} ({c.count})
                  </span>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
