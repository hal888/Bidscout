import React, { useEffect, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import {
  FileEdit,
  Link2,
  Loader2,
  PlusCircle,
  Sparkles,
  X,
  Zap,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';
import type { JobDetail } from '../types/api';

const PLATFORM_OPTIONS = [
  { key: 'upwork', label: 'Upwork' },
  { key: 'xiaohongshu', label: '小红书' },
  { key: 'yuanjisong', label: '猿急送' },
  { key: 'eleduck', label: '电鸭社区' },
  { key: 'freelancer', label: 'Freelancer' },
  { key: 'manual', label: '其他来源' },
];

interface ImportJobModalProps {
  open: boolean;
  availableSkills: string[];
  defaultSkill?: string;
  onClose: () => void;
  onImported: (job: JobDetail) => void;
}

export const ImportJobModal: React.FC<ImportJobModalProps> = ({
  open,
  availableSkills,
  defaultSkill,
  onClose,
  onImported,
}) => {
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<'smart_paste' | 'structured'>('smart_paste');
  const [platform, setPlatform] = useState('upwork');
  const [url, setUrl] = useState('');
  const [parseNotice, setParseNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [budgetText, setBudgetText] = useState('');
  const [clientCountry, setClientCountry] = useState('');
  const [skillsInput, setSkillsInput] = useState('');
  const [proposalSkill, setProposalSkill] = useState(defaultSkill || '');
  const [runAi, setRunAi] = useState(true);

  useEffect(() => {
    if (open && defaultSkill && !proposalSkill) {
      setProposalSkill(defaultSkill);
    }
  }, [open, defaultSkill, proposalSkill]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const parseUrlMutation = useMutation({
    mutationFn: () => bidscoutApi.parseJobUrl(url.trim()),
    onSuccess: (res) => {
      if (res.platform) setPlatform(res.platform);
      if (res.url) setUrl(res.url);
      if (res.title) setTitle(res.title);
      if (res.description) setDescription(res.description);
      if (res.budget_text) setBudgetText(res.budget_text);
      if (res.client_country) setClientCountry(res.client_country);
      if (res.skills && res.skills.length > 0) setSkillsInput(res.skills.join(', '));
      setParseNotice({ ok: res.fetched, text: res.message });
      if (res.fetched) {
        setMode('structured');
      }
    },
    onError: (err) => {
      setParseNotice({ ok: false, text: (err as Error).message });
    },
  });

  const importMutation = useMutation({
    mutationFn: () =>
      bidscoutApi.importJob({
        platform,
        title: mode === 'structured' ? title.trim() : title.trim(),
        description: description.trim(),
        url: url.trim() || undefined,
        budget_text: budgetText.trim() || undefined,
        client_country: clientCountry.trim() || undefined,
        skills: skillsInput
          .split(/[,，、\n]/)
          .map((s) => s.trim())
          .filter(Boolean),
        proposal_skill: proposalSkill || undefined,
        run_ai: runAi,
        auto_extract: mode === 'smart_paste',
      }),
    onSuccess: (createdJob) => {
      queryClient.invalidateQueries({ queryKey: ['jobs'] });
      queryClient.invalidateQueries({ queryKey: ['analytics-overview'] });
      setTitle('');
      setDescription('');
      setUrl('');
      setBudgetText('');
      setClientCountry('');
      setSkillsInput('');
      setParseNotice(null);
      onClose();
      onImported(createdJob);
    },
  });

  if (!open) return null;

  const canSubmit =
    mode === 'smart_paste'
      ? description.trim().length >= 5
      : title.trim().length >= 2 && description.trim().length >= 5;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div
        className="fixed inset-0 bg-slate-950/40 backdrop-blur-[2px]"
        onClick={onClose}
      />
      <div className="relative z-10 w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 flex flex-col max-h-[90vh]">
        {/* 头部 */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-200 bg-slate-50/80 rounded-t-2xl">
          <div className="flex items-center gap-2">
            <PlusCircle className="w-5 h-5 text-indigo-600" />
            <div>
              <h2 className="text-sm sm:text-base font-semibold text-slate-900">
                快速导入外部项目
              </h2>
              <p className="text-xs text-slate-500">
                支持链接自动解析（Freelancer/公开页）与整页一键粘贴（Upwork/猿急送）
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 表单内容 */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {/* 顶部链接自动解析条 */}
          <div className="space-y-1.5">
            <span className="text-xs font-semibold text-slate-700">
              项目链接（粘贴后可点击自动提取）
            </span>
            <div className="flex gap-2">
              <input
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="粘贴 Freelancer / Upwork / 猿急送 / 电鸭 项目链接..."
                className="flex-1 text-xs sm:text-sm px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
              />
              <button
                type="button"
                disabled={url.trim().length < 8 || parseUrlMutation.isPending}
                onClick={() => parseUrlMutation.mutate()}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-40 cursor-pointer shrink-0"
              >
                {parseUrlMutation.isPending ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Link2 className="w-3.5 h-3.5" />
                )}
                解析链接
              </button>
            </div>
            {parseNotice && (
              <div
                className={`text-xs px-3 py-2 rounded-xl border ${
                  parseNotice.ok
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                    : 'bg-amber-50 border-amber-200 text-amber-800'
                }`}
              >
                {parseNotice.text}
              </div>
            )}
          </div>

          {/* 来源平台 + 模式切换 */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {PLATFORM_OPTIONS.map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setPlatform(opt.key)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-semibold border transition-colors cursor-pointer ${
                    platform === opt.key
                      ? 'bg-slate-900 text-white border-slate-900'
                      : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="inline-flex rounded-lg bg-slate-100 p-0.5 border border-slate-200">
              <button
                type="button"
                onClick={() => setMode('smart_paste')}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                  mode === 'smart_paste' ? 'bg-white text-indigo-700 shadow-2xs' : 'text-slate-500'
                }`}
              >
                <Zap className="w-3.5 h-3.5" />
                整页一键粘贴
              </button>
              <button
                type="button"
                onClick={() => setMode('structured')}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                  mode === 'structured' ? 'bg-white text-indigo-700 shadow-2xs' : 'text-slate-500'
                }`}
              >
                <FileEdit className="w-3.5 h-3.5" />
                分字段填写
              </button>
            </div>
          </div>

          {mode === 'smart_paste' ? (
            <label className="block space-y-1.5">
              <span className="text-xs font-semibold text-slate-700">
                在原网页按 Cmd+A 全选复制后，直接粘贴到这里 <span className="text-rose-500">*</span>
              </span>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={10}
                placeholder="直接粘贴整个 Upwork / 猿急送详情页文字，无需手动删除导航栏或逐项填写标题/预算/国家/技能，AI 会自动清洗抽离并立即生成完整英文提案与译文..."
                className="w-full text-sm px-3 py-2.5 rounded-xl border border-slate-200 leading-relaxed focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
              />
            </label>
          ) : (
            <>
              <label className="block space-y-1.5">
                <span className="text-xs font-semibold text-slate-700">
                  项目标题 <span className="text-rose-500">*</span>
                </span>
                <input
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="粘贴项目标题，如：Build FastAPI + React Analytics Dashboard"
                  className="w-full text-sm px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                />
              </label>

              <label className="block space-y-1.5">
                <span className="text-xs font-semibold text-slate-700">
                  完整需求正文 <span className="text-rose-500">*</span>
                </span>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={6}
                  placeholder="粘贴完整需求描述（包含必答问题、防机器人暗号、技术栈等）..."
                  className="w-full text-sm px-3 py-2.5 rounded-xl border border-slate-200 leading-relaxed focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                />
              </label>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <label className="block space-y-1">
                  <span className="text-xs font-medium text-slate-600">预算范围（可选）</span>
                  <input
                    type="text"
                    value={budgetText}
                    onChange={(e) => setBudgetText(e.target.value)}
                    placeholder="USD 500 / ¥3000"
                    className="w-full text-xs px-3 py-2 rounded-xl border border-slate-200"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-xs font-medium text-slate-600">客户国家/地区（可选）</span>
                  <input
                    type="text"
                    value={clientCountry}
                    onChange={(e) => setClientCountry(e.target.value)}
                    placeholder="United States / 北京"
                    className="w-full text-xs px-3 py-2 rounded-xl border border-slate-200"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-xs font-medium text-slate-600">技能标签（逗号分隔）</span>
                  <input
                    type="text"
                    value={skillsInput}
                    onChange={(e) => setSkillsInput(e.target.value)}
                    placeholder="Python, FastAPI"
                    className="w-full text-xs px-3 py-2 rounded-xl border border-slate-200"
                  />
                </label>
              </div>
            </>
          )}

          {/* AI 选项 */}
          <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-3 flex flex-wrap items-center justify-between gap-3">
            <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={runAi}
                onChange={(e) => setRunAi(e.target.checked)}
                className="w-4 h-4 accent-indigo-600"
              />
              立即调用 AI 打分并生成完整提案与译文
            </label>

            {runAi && availableSkills.length > 0 && (
              <div className="flex items-center gap-1.5">
                <span className="text-xs text-slate-500">使用 Skill：</span>
                <select
                  value={proposalSkill}
                  onChange={(e) => setProposalSkill(e.target.value)}
                  className="text-xs px-2.5 py-1 rounded-lg border border-slate-300 bg-white text-slate-700"
                >
                  {availableSkills.map((sk) => (
                    <option key={sk} value={sk}>
                      {sk}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {importMutation.isError && (
            <div className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2 text-xs text-rose-700">
              导入失败：{(importMutation.error as Error).message}
            </div>
          )}
        </div>

        {/* 底部操作栏 */}
        <div className="px-5 py-3.5 border-t border-slate-200 bg-slate-50 rounded-b-2xl flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl text-xs font-medium text-slate-600 hover:bg-slate-200/70 cursor-pointer"
          >
            取消
          </button>
          <button
            type="button"
            disabled={!canSubmit || importMutation.isPending}
            onClick={() => importMutation.mutate()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer shadow-xs"
          >
            {importMutation.isPending ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                {mode === 'smart_paste' ? 'AI 智能抽取并生成提案中...' : 'AI 生成提案中...'}
              </>
            ) : (
              <>
                <Sparkles className="w-4 h-4" />
                {mode === 'smart_paste' ? '智能提取并生成提案' : runAi ? '导入并生成提案' : '仅保存入库'}
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
