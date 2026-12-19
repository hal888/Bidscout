import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { bidscoutApi } from './api/client';
import { AppShell, type NavKey } from './components/AppShell';
import { JobDetailDrawer } from './components/JobDetailDrawer';
import { BidBoardPage } from './pages/BidBoardPage';
import { DashboardPage } from './pages/DashboardPage';
import { JobsInboxPage } from './pages/JobsInboxPage';
import { MonitorPage } from './pages/MonitorPage';
import { SettingsPage } from './pages/SettingsPage';
import { SkillsPage } from './pages/SkillsPage';
import { getTodayUtc8Date } from './types/api';

export const App: React.FC = () => {
  const [activeNav, setActiveNav] = useState<NavKey>('inbox');
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [inboxDateFilter, setInboxDateFilter] = useState<string | null>(() => getTodayUtc8Date());
  const [inboxDefaultTab, setInboxDefaultTab] = useState<'inbox' | 'all'>('inbox');

  const { data: overview } = useQuery({
    queryKey: ['analytics-overview', { badge: 'all' }],
    queryFn: () => bidscoutApi.getAnalyticsOverview({ range: 'all' }),
    refetchInterval: 60_000,
  });

  const { data: skillsData } = useQuery({
    queryKey: ['skills'],
    queryFn: bidscoutApi.listSkills,
  });

  const availableSkills = (skillsData?.items || []).map((s) => s.name);

  return (
    <AppShell
      activeNav={activeNav}
      onNavigate={setActiveNav}
      inboxPendingCount={overview?.kpi.inbox_pending || 0}
      activeSkillName={skillsData?.active_skill}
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

