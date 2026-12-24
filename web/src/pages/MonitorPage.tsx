import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  FileText,
  Loader2,
  Play,
  RefreshCw,
  Terminal,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';

export const MonitorPage: React.FC = () => {
  const queryClient = useQueryClient();
  const [dryRun, setDryRun] = useState(false);

  const { data: statusData } = useQuery({
    queryKey: ['radar-status'],
    queryFn: bidscoutApi.getRadarStatus,
    refetchInterval: 15_000,
  });

  const {
    data: logsData,
    isFetching: refreshingLogs,
    refetch: refetchLogs,
  } = useQuery({
    queryKey: ['radar-logs'],
    queryFn: () => bidscoutApi.getRadarLogs(120),
    refetchInterval: 10_000,
  });

  const { data: summaryData, refetch: refetchSummary } = useQuery({
    queryKey: ['daily-summary-preview'],
    queryFn: () => bidscoutApi.previewDailySummary(),
  });

  const runOnceMutation = useMutation({
    mutationFn: () => bidscoutApi.runRadarOnce(dryRun),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['radar-status'] });
      queryClient.invalidateQueries({ queryKey: ['radar-logs'] });
      queryClient.invalidateQueries({ queryKey: ['jobs'] });
      queryClient.invalidateQueries({ queryKey: ['analytics-overview'] });
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
            雷达运行监控
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            一键手动执行采集、预览每日采集总结、实时排查运行日志
          </p>
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => setDryRun(e.target.checked)}
              className="w-3.5 h-3.5 accent-indigo-600"
            />
            Dry-Run（仅入库不推送）
          </label>
          <button
            type="button"
            disabled={runOnceMutation.isPending}
            onClick={() => runOnceMutation.mutate()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 disabled:opacity-50 shadow-xs cursor-pointer"
          >
            {runOnceMutation.isPending ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Play className="w-4 h-4" />
            )}
            立即抓取一轮
          </button>
        </div>
      </div>

      {runOnceMutation.data && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 text-xs text-emerald-900 space-y-1.5">
          <div className="font-semibold">
            ✅ 手动抓取完成（数据源：{runOnceMutation.data.sources_run.join(', ')}）
          </div>
          {Object.entries(runOnceMutation.data.stats_by_source).map(([src, st]) => (
            <div key={src} className="font-mono text-[11px] text-emerald-800">
              {src}: total={st.total}, dup={st.skipped_dup}, l1_out={st.filtered_l1}, ai_out={st.filtered_ai}, notified={st.notified}
            </div>
          ))}
        </div>
      )}

      {runOnceMutation.isError && (
        <div className="rounded-xl bg-rose-50 border border-rose-200 p-4 text-xs text-rose-700">
          抓取失败：{(runOnceMutation.error as Error).message}
        </div>
      )}

      {/* 状态摘要卡片 */}
      {statusData && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
            <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
              <Activity className="w-4 h-4 text-emerald-500" />
              已启用数据源
            </div>
            <div className="text-sm font-semibold text-slate-900">
              {statusData.enabled_sources.join(' · ') || '无'}
            </div>
          </div>

          <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
            <div className="text-xs font-medium text-slate-500">已启用推送渠道</div>
            <div className="text-sm font-semibold text-slate-900">
              {statusData.enabled_notifiers.join(' · ') || '无'}
            </div>
          </div>

          <div className="rounded-2xl bg-white border border-slate-200/80 p-4 shadow-2xs space-y-1.5">
            <div className="text-xs font-medium text-slate-500">数据库状态分布</div>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(statusData.db_stats).map(([k, v]) => (
                <span
                  key={k}
                  className="text-[11px] px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-medium"
                >
                  {k}: {v}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 昨日采集总结预览 */}
      {summaryData && (
        <div className="rounded-2xl bg-white border border-slate-200/80 shadow-2xs overflow-hidden">
          <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <FileText className="w-4 h-4 text-indigo-600" />
              {summaryData.title}
            </div>
            <button
              type="button"
              onClick={() => refetchSummary()}
              className="text-xs text-slate-500 hover:text-slate-800 inline-flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              刷新预览
            </button>
          </div>
          <pre className="p-4 text-xs text-slate-700 whitespace-pre-wrap leading-relaxed font-sans max-h-64 overflow-y-auto">
            {summaryData.markdown}
          </pre>
        </div>
      )}

      {/* 实时日志尾部 */}
      <div className="rounded-2xl bg-slate-950 border border-slate-800 shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between text-xs text-slate-300">
          <div className="flex items-center gap-2">
            <Terminal className="w-4 h-4 text-emerald-400" />
            <span>最新运行日志 · 最新在前（{logsData?.log_file || '暂无日志文件'}）</span>
          </div>
          <button
            type="button"
            onClick={() => refetchLogs()}
            className="inline-flex items-center gap-1 text-slate-400 hover:text-white cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshingLogs ? 'animate-spin' : ''}`} />
            刷新
          </button>
        </div>
        <pre className="p-4 text-[11px] font-mono text-slate-200 leading-relaxed max-h-80 overflow-y-auto whitespace-pre-wrap">
          {logsData && logsData.lines.length > 0
            ? logsData.lines.join('\n')
            : '暂无日志输出，启动 python -m src.main 后将实时显示采集与分析日志。'}
        </pre>
      </div>
    </div>
  );
};

