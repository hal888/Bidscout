import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Loader2, Sparkles } from 'lucide-react';
import { bidscoutApi } from '../api/client';
import { BID_STATUS_META, type BidStatus, type JobItem } from '../types/api';

interface BidBoardPageProps {
  onSelectJob: (jobId: number) => void;
}

const BOARD_COLUMNS: BidStatus[] = ['bid_sent', 'replied', 'interviewing', 'won', 'lost'];

export const BidBoardPage: React.FC<BidBoardPageProps> = ({ onSelectJob }) => {
  const { data, isLoading } = useQuery({
    queryKey: ['jobs', { board: true }],
    queryFn: () => bidscoutApi.listJobs({ page: 1, page_size: 100 }),
  });

  if (isLoading) {
    return (
      <div className="py-20 flex items-center justify-center text-slate-400 gap-2">
        <Loader2 className="w-5 h-5 animate-spin" />
        加载跟进看板中...
      </div>
    );
  }

  const grouped: Record<BidStatus, JobItem[]> = {
    new: [],
    bid_sent: [],
    replied: [],
    interviewing: [],
    won: [],
    lost: [],
    ignored: [],
  };
  (data?.items || []).forEach((item) => {
    const st = (item.bid_status as BidStatus) || 'new';
    if (grouped[st]) grouped[st].push(item);
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
          投标跟进看板
        </h1>
        <p className="text-sm text-slate-500">
          集中跟踪已投递项目的回复与成交进度，点击卡片可快速更新状态与复盘备注
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3.5">
        {BOARD_COLUMNS.map((colStatus) => {
          const meta = BID_STATUS_META[colStatus];
          const items = grouped[colStatus];
          return (
            <div
              key={colStatus}
              className="rounded-2xl bg-slate-100/80 border border-slate-200/80 p-3 flex flex-col min-h-[260px]"
            >
              <div className="flex items-center justify-between px-1 pb-2.5 mb-2 border-b border-slate-200/70">
                <div className="flex items-center gap-2">
                  <span className={`w-2 h-2 rounded-full ${meta.dotClass}`} />
                  <span className="text-xs font-semibold text-slate-800">{meta.label}</span>
                </div>
                <span className="text-xs font-semibold text-slate-500 bg-white px-2 py-0.5 rounded-full">
                  {items.length}
                </span>
              </div>

              <div className="space-y-2 flex-1">
                {items.length === 0 ? (
                  <div className="py-8 text-center text-xs text-slate-400">暂无记录</div>
                ) : (
                  items.map((job) => (
                    <button
                      key={job.id}
                      type="button"
                      onClick={() => onSelectJob(job.id)}
                      className="w-full text-left rounded-xl bg-white border border-slate-200/80 hover:border-indigo-300 hover:shadow-xs p-3 space-y-1.5 transition-all cursor-pointer"
                    >
                      <div className="text-xs font-semibold text-slate-900 line-clamp-2 leading-snug">
                        {job.title}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {job.bid_amount ? `报价 ${job.bid_amount}` : job.budget_text || '未标明预算'}
                      </div>
                      {job.proposal_skill && (
                        <div className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded bg-violet-50 text-violet-700">
                          <Sparkles className="w-2.5 h-2.5" />
                          {job.proposal_skill}
                        </div>
                      )}
                      {job.bid_notes && (
                        <p className="text-[11px] text-slate-500 line-clamp-2 pt-1 border-t border-slate-100">
                          {job.bid_notes}
                        </p>
                      )}
                    </button>
                  ))
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

