import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Check,
  CheckCircle2,
  Edit3,
  FileText,
  Loader2,
  Save,
  Sparkles,
  UserCheck,
  X,
} from 'lucide-react';
import { bidscoutApi } from '../api/client';

export const SkillsPage: React.FC = () => {
  const queryClient = useQueryClient();
  const [subTab, setSubTab] = useState<'skills' | 'profile'>('skills');
  const [editingSkill, setEditingSkill] = useState<string | null>(null);
  const [skillDraft, setSkillDraft] = useState('');
  const [profileDraft, setProfileDraft] = useState('');
  const [savedTip, setSavedTip] = useState('');

  const { data, isLoading } = useQuery({
    queryKey: ['skills'],
    queryFn: bidscoutApi.listSkills,
  });

  const { data: skillDoc, isLoading: loadingSkillDoc } = useQuery({
    queryKey: ['skill-doc', editingSkill],
    queryFn: () => bidscoutApi.getSkillDoc(editingSkill!),
    enabled: editingSkill !== null,
  });

  const { data: profileDoc, isLoading: loadingProfile } = useQuery({
    queryKey: ['profile-doc'],
    queryFn: bidscoutApi.getProfileDoc,
    enabled: subTab === 'profile',
  });

  useEffect(() => {
    if (!editingSkill) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setEditingSkill(null);
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [editingSkill]);

  useEffect(() => {
    if (skillDoc) setSkillDraft(skillDoc.content);
  }, [skillDoc]);

  useEffect(() => {
    if (profileDoc) setProfileDraft(profileDoc.content);
  }, [profileDoc]);

  const switchMutation = useMutation({
    mutationFn: (skillName: string) => bidscoutApi.setActiveSkill(skillName),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['skills'] });
      queryClient.invalidateQueries({ queryKey: ['config'] });
    },
  });

  const saveSkillDocMutation = useMutation({
    mutationFn: () => bidscoutApi.updateSkillDoc(editingSkill!, skillDraft),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['skill-doc', editingSkill] });
      queryClient.invalidateQueries({ queryKey: ['skills'] });
      setSavedTip(`已保存 ${editingSkill}/SKILL.md`);
      setTimeout(() => setSavedTip(''), 2500);
    },
  });

  const saveProfileMutation = useMutation({
    mutationFn: () => bidscoutApi.updateProfileDoc(profileDraft),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['profile-doc'] });
      setSavedTip('已保存个人能力画像 config/profile.md');
      setTimeout(() => setSavedTip(''), 2500);
    },
  });

  if (isLoading || !data) {
    return (
      <div className="py-20 flex items-center justify-center text-slate-400 gap-2">
        <Loader2 className="w-5 h-5 animate-spin" />
        加载竞标 Skill 列表中...
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900">
            竞标 Skill 实验室
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            热切换默认提案 Skill、在线微调 <code className="text-xs bg-slate-100 px-1 py-0.5 rounded">SKILL.md</code> 与个人能力画像 <code className="text-xs bg-slate-100 px-1 py-0.5 rounded">profile.md</code>
          </p>
        </div>

        {/* 二级 Tab：竞标 Skill / 个人能力画像 */}
        <div className="inline-flex rounded-xl bg-slate-200/70 p-1 self-start">
          <button
            type="button"
            onClick={() => setSubTab('skills')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
              subTab === 'skills' ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-600'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            竞标 Skill ({data.items.length})
          </button>
          <button
            type="button"
            onClick={() => setSubTab('profile')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
              subTab === 'profile' ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-600'
            }`}
          >
            <UserCheck className="w-3.5 h-3.5" />
            个人能力画像
          </button>
        </div>
      </div>

      {savedTip && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-2.5 text-xs font-medium text-emerald-800 flex items-center gap-2">
          <Check className="w-4 h-4 text-emerald-600" />
          {savedTip}
        </div>
      )}

      {subTab === 'skills' ? (
        <>
          <div className="rounded-xl bg-indigo-50/70 border border-indigo-100 px-4 py-3 text-xs text-indigo-900 flex flex-wrap items-center justify-between gap-2">
            <span>
              当前默认 Skill：<strong>{data.active_skill}</strong>
            </span>
            <span>
              提案译文语言：<strong>{data.translation_language || '未开启'}</strong>
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {data.items.map((skill) => {
              const isSwitching =
                switchMutation.isPending && switchMutation.variables === skill.name;
              return (
                <div
                  key={skill.name}
                  className={`rounded-2xl border p-5 flex flex-col justify-between gap-4 transition-all ${
                    skill.is_active
                      ? 'bg-white border-indigo-500 ring-2 ring-indigo-500/15 shadow-xs'
                      : 'bg-white border-slate-200/80 hover:border-slate-300'
                  }`}
                >
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Sparkles
                          className={`w-4 h-4 ${skill.is_active ? 'text-indigo-600' : 'text-slate-400'}`}
                        />
                        <h3 className="text-base font-semibold text-slate-900">{skill.name}</h3>
                      </div>
                      {skill.is_active && (
                        <span className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-0.5 rounded-full bg-indigo-100 text-indigo-700">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          当前启用
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-slate-600 leading-relaxed">
                      {skill.description || '内置竞标提案写作规范。'}
                    </p>
                    <div className="text-[11px] text-slate-400 font-mono truncate">{skill.path}</div>
                  </div>

                  <div className="pt-3 border-t border-slate-100 flex items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingSkill(skill.name)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-200 text-slate-700 hover:bg-slate-50 cursor-pointer"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      在线编辑 SKILL.md
                    </button>

                    {skill.is_active ? (
                      <span className="text-xs font-medium text-indigo-600">默认生效中</span>
                    ) : (
                      <button
                        type="button"
                        disabled={switchMutation.isPending}
                        onClick={() => switchMutation.mutate(skill.name)}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
                      >
                        {isSwitching && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                        设为默认
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {/* SKILL.md 在线编辑弹窗 */}
          {editingSkill && (
            <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
              <div
                className="fixed inset-0 bg-slate-950/40 backdrop-blur-[2px]"
                onClick={() => setEditingSkill(null)}
              />
              <div className="relative z-10 w-full max-w-3xl bg-white rounded-2xl shadow-2xl border border-slate-200 flex flex-col max-h-[85vh]">
                <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200">
                  <div className="flex items-center gap-2">
                    <FileText className="w-4 h-4 text-indigo-600" />
                    <span className="text-sm font-semibold text-slate-900">
                      编辑 {editingSkill} / SKILL.md
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setEditingSkill(null)}
                    className="p-1 rounded-lg text-slate-400 hover:text-slate-700 cursor-pointer"
                  >
                    <X className="w-5 h-5" />
                  </button>
                </div>

                <div className="flex-1 p-4 overflow-hidden flex flex-col min-h-0">
                  {loadingSkillDoc ? (
                    <div className="py-16 flex items-center justify-center text-slate-400 gap-2">
                      <Loader2 className="w-5 h-5 animate-spin" />
                      读取 Skill 原文中...
                    </div>
                  ) : (
                    <textarea
                      value={skillDraft}
                      onChange={(e) => setSkillDraft(e.target.value)}
                      rows={18}
                      className="w-full flex-1 min-h-[320px] resize-none font-mono text-xs sm:text-sm text-slate-800 leading-relaxed rounded-xl border border-slate-200 p-3.5 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                    />
                  )}
                </div>

                <div className="px-5 py-3 border-t border-slate-200 bg-slate-50 rounded-b-2xl flex items-center justify-between">
                  <span className="text-xs text-slate-400">保存后下一次 AI 分析与重写即生效</span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingSkill(null)}
                      className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-slate-600 hover:bg-slate-200/70 cursor-pointer"
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      disabled={saveSkillDocMutation.isPending}
                      onClick={() => saveSkillDocMutation.mutate()}
                      className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
                    >
                      {saveSkillDocMutation.isPending ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Save className="w-3.5 h-3.5" />
                      )}
                      保存 SKILL.md
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </>
      ) : (
        /* 个人能力画像编辑器 */
        <div className="rounded-2xl bg-white border border-slate-200/80 shadow-2xs overflow-hidden">
          <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between gap-2">
            <div>
              <div className="text-sm font-semibold text-slate-900">
                个人履历与量化成果画像（{profileDoc?.path || 'config/profile.md'}）
              </div>
              <div className="text-xs text-slate-500">
                所有竞标 Skill 均严格基于本画像提取真实量化指标，不会捏造不存在的经历
              </div>
            </div>
            <button
              type="button"
              disabled={saveProfileMutation.isPending}
              onClick={() => saveProfileMutation.mutate()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer shrink-0"
            >
              {saveProfileMutation.isPending ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Save className="w-3.5 h-3.5" />
              )}
              保存画像
            </button>
          </div>
          <div className="p-4">
            {loadingProfile ? (
              <div className="py-16 flex items-center justify-center text-slate-400 gap-2">
                <Loader2 className="w-5 h-5 animate-spin" />
                读取个人画像中...
              </div>
            ) : (
              <textarea
                value={profileDraft}
                onChange={(e) => setProfileDraft(e.target.value)}
                rows={20}
                placeholder="在此维护你的核心技术栈、代表项目量化指标与英文署名..."
                className="w-full font-mono text-xs sm:text-sm text-slate-800 leading-relaxed rounded-xl border border-slate-200 p-4 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
};
