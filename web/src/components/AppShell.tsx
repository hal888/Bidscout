import React from 'react';
import {
  Activity,
  BarChart3,
  Briefcase,
  Inbox,
  LogOut,
  Radar,
  Settings,
  Sparkles,
} from 'lucide-react';

export type NavKey = 'dashboard' | 'inbox' | 'board' | 'skills' | 'settings' | 'monitor';

interface AppShellProps {
  activeNav: NavKey;
  onNavigate: (nav: NavKey) => void;
  inboxPendingCount?: number;
  activeSkillName?: string;
  /** 开启登录保护时展示当前登录用户名与退出按钮 */
  authUsername?: string | null;
  onLogout?: () => void;
  children: React.ReactNode;
}

const NAV_ITEMS: Array<{ key: NavKey; label: string; shortLabel: string; icon: React.ComponentType<{ className?: string }> }> = [
  { key: 'dashboard', label: '数据概览', shortLabel: '概览', icon: BarChart3 },
  { key: 'inbox', label: '接单工作台', shortLabel: '工作台', icon: Inbox },
  { key: 'board', label: '投标跟进', shortLabel: '跟进', icon: Briefcase },
  { key: 'skills', label: 'Skill 实验室', shortLabel: 'Skill', icon: Sparkles },
  { key: 'settings', label: '规则与配置', shortLabel: '配置', icon: Settings },
  { key: 'monitor', label: '雷达监控', shortLabel: '监控', icon: Activity },
];

export const AppShell: React.FC<AppShellProps> = ({
  activeNav,
  onNavigate,
  inboxPendingCount = 0,
  activeSkillName,
  authUsername,
  onLogout,
  children,
}) => {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col md:flex-row">
      {/* 桌面端左侧导航栏 */}
      <aside className="hidden md:flex md:w-60 md:flex-col md:fixed md:inset-y-0 bg-slate-950 text-slate-100 border-r border-slate-800">
        <div className="flex items-center gap-2.5 px-5 h-16 border-b border-slate-800/80">
          <div className="w-8 h-8 rounded-lg bg-indigo-500 flex items-center justify-center shadow-sm">
            <Radar className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="font-semibold tracking-tight text-white leading-tight">BidScout</div>
            <div className="text-[11px] text-slate-400">智能接单雷达控制台</div>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeNav === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => onNavigate(item.key)}
                className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition-colors cursor-pointer ${
                  active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-300 hover:bg-slate-800/80 hover:text-white'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="w-4 h-4" />
                  {item.label}
                </span>
                {item.key === 'inbox' && inboxPendingCount > 0 && (
                  <span
                    className={`text-xs px-2 py-0.5 rounded-full font-semibold ${
                      active ? 'bg-white/20 text-white' : 'bg-indigo-500/20 text-indigo-300'
                    }`}
                  >
                    {inboxPendingCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-800/80 space-y-2.5">
          <div className="rounded-lg bg-slate-900 border border-slate-800 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400 mb-1">
              当前默认提案 Skill
            </div>
            <div className="text-xs font-medium text-indigo-300 truncate">
              {activeSkillName || 'bid-proposal'}
            </div>
          </div>

          {onLogout && (
            <button
              type="button"
              onClick={onLogout}
              className="w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium text-slate-300 bg-slate-900 hover:bg-slate-800 hover:text-white border border-slate-800 transition-colors cursor-pointer"
            >
              <span className="truncate">当前账号：{authUsername || 'admin'}</span>
              <span className="flex items-center gap-1 text-rose-300 shrink-0">
                <LogOut className="w-3.5 h-3.5" />
                退出
              </span>
            </button>
          )}
        </div>
      </aside>

      {/* 移动端顶部栏 */}
      <header className="md:hidden sticky top-0 z-30 flex items-center justify-between px-4 h-14 bg-slate-950 text-white border-b border-slate-800">
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-indigo-500 flex items-center justify-center">
            <Radar className="w-4 h-4 text-white" />
          </div>
          <span className="font-semibold tracking-tight">BidScout</span>
        </div>
        <div className="flex items-center gap-2">
          {activeSkillName && (
            <span className="text-[11px] px-2 py-1 rounded-md bg-slate-800 text-indigo-300 max-w-[140px] truncate">
              {activeSkillName}
            </span>
          )}
          {onLogout && (
            <button
              type="button"
              onClick={onLogout}
              title="退出登录"
              className="p-1.5 rounded-md bg-slate-800 text-slate-300 hover:text-white"
            >
              <LogOut className="w-4 h-4" />
            </button>
          )}
        </div>
      </header>

      {/* 主内容区 */}
      <main className="flex-1 md:pl-60 pb-20 md:pb-8">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-5 sm:py-6">
          {children}
        </div>
      </main>

      {/* 移动端底部导航栏（适配手机浏览器 / PWA / 未来 Capacitor App） */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 bg-white/95 backdrop-blur border-t border-slate-200 safe-bottom">
        <div className="grid grid-cols-6 h-14">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeNav === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => onNavigate(item.key)}
                className={`relative flex flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${
                  active ? 'text-indigo-600' : 'text-slate-500'
                }`}
              >
                <Icon className="w-5 h-5" />
                <span>{item.shortLabel}</span>
                {item.key === 'inbox' && inboxPendingCount > 0 && (
                  <span className="absolute top-1.5 right-4 min-w-4 h-4 px-1 rounded-full bg-indigo-600 text-white text-[10px] flex items-center justify-center">
                    {inboxPendingCount > 99 ? '99+' : inboxPendingCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </nav>
    </div>
  );
};

