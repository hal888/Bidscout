import React, { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  bidscoutApi,
  setUnauthorizedHandler,
  type AuthStatusResponse,
} from './api/client';
import { AppShell, type NavKey } from './components/AppShell';
import { JobDetailDrawer } from './components/JobDetailDrawer';
import { BidBoardPage } from './pages/BidBoardPage';
import { DashboardPage } from './pages/DashboardPage';
import { JobsInboxPage } from './pages/JobsInboxPage';
import { LoginPage } from './pages/LoginPage';
import { MonitorPage } from './pages/MonitorPage';
import { SettingsPage } from './pages/SettingsPage';
import { SkillsPage } from './pages/SkillsPage';
import { getTodayUtc8Date } from './types/api';

export const App: React.FC = () => {
  const queryClient = useQueryClient();
  const [activeNav, setActiveNav] = useState<NavKey>('inbox');
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [inboxDateFilter, setInboxDateFilter] = useState<string | null>(() => getTodayUtc8Date());
  const [inboxDefaultTab, setInboxDefaultTab] = useState<'inbox' | 'all'>('inbox');

  // 1. 启动时探测服务端是否启用了登录保护及当前 Cookie 会话是否有效
  const {
    data: authStatus,
    isLoading: authLoading,
  } = useQuery({
    queryKey: ['auth-status'],
    queryFn: bidscoutApi.getAuthStatus,
    retry: false,
    staleTime: 60_000,
  });

  // 2. 注册全局 401 回调：会话过期或被吊销时立即清理缓存并切回登录页
  useEffect(() => {
    setUnauthorizedHandler(() => {
      queryClient.setQueryData<AuthStatusResponse | undefined>(['auth-status'], (prev) =>
        prev
          ? { ...prev, authenticated: false, username: null }
          : {
              auth_enabled: true,
              authenticated: false,
              username: null,
              password_login_enabled: true,
              api_key_login_enabled: false,
            }
      );
      queryClient.removeQueries({
        predicate: (q) => q.queryKey[0] !== 'auth-status',
      });
    });
    return () => setUnauthorizedHandler(null);
  }, [queryClient]);

  // 仅当会话已认证（或本地免登模式）时才加载业务接口，避免未登录状态触发大量 401
  const canLoadData = Boolean(authStatus && (!authStatus.auth_enabled || authStatus.authenticated));

  const { data: overview } = useQuery({
    queryKey: ['analytics-overview', { badge: 'all' }],
    queryFn: () => bidscoutApi.getAnalyticsOverview({ range: 'all' }),
    refetchInterval: 60_000,
    enabled: canLoadData,
  });

  const { data: skillsData } = useQuery({
    queryKey: ['skills'],
    queryFn: bidscoutApi.listSkills,
    enabled: canLoadData,
  });

  const handleLoginSuccess = (nextStatus: AuthStatusResponse) => {
    queryClient.setQueryData(['auth-status'], nextStatus);
    queryClient.invalidateQueries({
      predicate: (q) => q.queryKey[0] !== 'auth-status',
    });
  };

  const handleLogout = async () => {
    try {
      const nextStatus = await bidscoutApi.logout();
      queryClient.setQueryData(['auth-status'], nextStatus);
    } finally {
      setSelectedJobId(null);
      queryClient.removeQueries({
        predicate: (q) => q.queryKey[0] !== 'auth-status',
      });
    }
  };

  if (authLoading) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-300 flex items-center justify-center text-sm">
        正在验证访问权限...
      </div>
    );
  }

  if (authStatus && authStatus.auth_enabled && !authStatus.authenticated) {
    return <LoginPage authStatus={authStatus} onLoginSuccess={handleLoginSuccess} />;
  }

  const availableSkills = (skillsData?.items || []).map((s) => s.name);

  return (
    <AppShell
      activeNav={activeNav}
      onNavigate={setActiveNav}
      inboxPendingCount={overview?.kpi.inbox_pending || 0}
      activeSkillName={skillsData?.active_skill}
      authUsername={authStatus?.auth_enabled ? authStatus.username : null}
      onLogout={authStatus?.auth_enabled ? handleLogout : undefined}
    >
      {activeNav === 'dashboard' && (
        <DashboardPage
          onGoToInbox={(dateStr) => {
            if (dateStr) {
              setInboxDateFilter(dateStr);
              setInboxDefaultTab('all');
            } else {
              setInboxDateFilter(getTodayUtc8Date());
              setInboxDefaultTab('inbox');
            }
            setActiveNav('inbox');
          }}
        />
      )}
      {activeNav === 'inbox' && (
        <JobsInboxPage
          availableSkills={availableSkills}
          activeSkill={skillsData?.active_skill}
          dateFilter={inboxDateFilter}
          initialTab={inboxDefaultTab}
          onDateFilterChange={setInboxDateFilter}
          onSelectJob={(id) => setSelectedJobId(id)}
        />
      )}
      {activeNav === 'board' && (
        <BidBoardPage onSelectJob={(id) => setSelectedJobId(id)} />
      )}
      {activeNav === 'skills' && <SkillsPage />}
      {activeNav === 'settings' && <SettingsPage availableSkills={availableSkills} />}
      {activeNav === 'monitor' && <MonitorPage />}

      <JobDetailDrawer
        jobId={selectedJobId}
        availableSkills={availableSkills}
        onClose={() => setSelectedJobId(null)}
      />
    </AppShell>
  );
};

export default App;
