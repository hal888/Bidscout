/**
 * BidScout Chrome 接单剪藏助手（Manifest V3）
 *
 * 支持双模式自动切换：
 * 1. 单条详情页模式：提取当前项目正文并同步 AI 打分与生成英文提案；
 * 2. 列表页批量模式：自动识别猿急送、Upwork 等多项目列表卡片，自动排除「已完成」项目，
 *    支持勾选后调用 /api/v1/jobs/import-batch 后台异步去重与两阶段省 Token 精筛。
 */

const DEFAULT_SERVER_URL = 'http://127.0.0.1:18080';

let pageContext = {
  url: '',
  title: '',
  text: '',
  platform: 'manual',
  skills: [],
  clientCountry: '',
  structured: false,
};

let batchItems = [];
let selectedBatchIndexes = new Set();
let isBatchMode = false;

let serverConfig = {
  serverUrl: DEFAULT_SERVER_URL,
  apiKey: '',
};

const $ = (id) => document.getElementById(id);

function detectPlatform(url) {
  const lower = (url || '').toLowerCase();
  if (lower.includes('xiaohongshu.com') || lower.includes('xhslink.com')) return 'xiaohongshu';
  if (lower.includes('upwork.com')) return 'upwork';
  if (lower.includes('yuanjisong.com')) return 'yuanjisong';
  if (lower.includes('freelancer.com')) return 'freelancer';
  if (lower.includes('eleduck.com')) return 'eleduck';
  if (lower.includes('github.com')) return 'github_issues';
  if (lower.includes('reddit.com')) return 'reddit';
  if (lower.includes('v2ex.com')) return 'v2ex';
  return 'manual';
}

function platformLabel(plat) {
  const map = {
    xiaohongshu: '小红书（主动拓客）',
    upwork: 'Upwork',
    yuanjisong: '猿急送',
    freelancer: 'Freelancer',
    eleduck: '电鸭社区',
    github_issues: 'GitHub Issues',
    reddit: 'Reddit',
    v2ex: 'V2EX',
    manual: '网页剪藏',
  };
  return map[plat] || plat;
}

function showStatus(type, message) {
  const box = $('statusBox');
  box.className = `status ${type}`;
  box.textContent = message;
  box.classList.remove('hidden');
}

function hideStatus() {
  $('statusBox').classList.add('hidden');
}

function buildHeaders() {
  const headers = { 'Content-Type': 'application/json' };
  if (serverConfig.apiKey) {
    headers['X-API-Key'] = serverConfig.apiKey;
  }
  return headers;
}

async function loadSettings() {
  const stored = await chrome.storage.local.get([
    'serverUrl',
    'apiKey',
    'notifyHighScore',
    'autoWatchConfig',
    'autoWatchStatus',
  ]);
  serverConfig.serverUrl = (stored.serverUrl || DEFAULT_SERVER_URL).replace(/\/$/, '');
  serverConfig.apiKey = (stored.apiKey || '').trim();
  $('serverUrlInput').value = serverConfig.serverUrl;
  $('apiKeyInput').value = serverConfig.apiKey;
  // 默认开启高分同步推送，并记住用户上次的勾选偏好
  $('notifyHighScoreCheckbox').checked =
    stored.notifyHighScore === undefined ? true : Boolean(stored.notifyHighScore);

  // 回显自动巡检配置与最近巡检状态
  const aw = {
    enabled: false,
    intervalMinutes: 20,
    urls: ['https://www.yuanjisong.com/job'],
    ...(stored.autoWatchConfig || {}),
  };
  $('autoWatchEnabled').checked = Boolean(aw.enabled);
  $('autoWatchInterval').value = String(aw.intervalMinutes || 20);
  $('autoWatchUrls').value = (aw.urls || []).join('\n');
  $('toggleAutoWatchBtn').classList.toggle('is-active', Boolean(aw.enabled));
  if (stored.autoWatchStatus && stored.autoWatchStatus.summary) {
    $('autoWatchStatusText').textContent = stored.autoWatchStatus.summary;
  }
}

async function loadSkills() {
  const select = $('skillSelect');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const res = await fetch(`${serverConfig.serverUrl}/api/v1/skills`, {
      headers: buildHeaders(),
      signal: controller.signal,
    });
    if (!res.ok) return;
    const data = await res.json();
    const active = data.active_skill || '';
    select.innerHTML = '';
    const defaultOpt = document.createElement('option');
    defaultOpt.value = '';
    defaultOpt.textContent = active ? `默认 (${active})` : '使用服务端默认 Skill';
    select.appendChild(defaultOpt);

    (data.items || []).forEach((item) => {
      const opt = document.createElement('option');
      opt.value = item.name;
      opt.textContent = item.is_active ? `${item.name} ★` : item.name;
      select.appendChild(opt);
    });
  } catch {
    // 服务暂未启动或超时时保持默认下拉选项
  } finally {
    clearTimeout(timer);
  }
}

function updateClipButtonLabel() {
  const btn = $('clipBtn');
  if (isBatchMode) {
    const count = selectedBatchIndexes.size;
    btn.disabled = count === 0;
    btn.textContent =
      count > 0 ? `⚡ 批量导入已选项目（${count} 条）` : '请先勾选至少 1 个项目';
  } else {
    btn.disabled = !pageContext.text;
    btn.textContent = '⚡ 一键导入并生成提案';
  }
}

function renderBatchList() {
  const container = $('batchList');
  container.innerHTML = '';

  const openCount = batchItems.filter((it) => !it.closed).length;
  const closedCount = batchItems.length - openCount;
  $('batchSummary').textContent =
    closedCount > 0
      ? `识别到 ${batchItems.length} 条（在招 ${openCount} / 已跳过已完成 ${closedCount}）`
      : `识别到 ${batchItems.length} 条在招项目`;

  batchItems.forEach((item, idx) => {
    const label = document.createElement('label');
    label.className = `batch-item${item.closed ? ' is-closed' : ''}`;

    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = selectedBatchIndexes.has(idx);
    cb.addEventListener('change', () => {
      if (cb.checked) {
        selectedBatchIndexes.add(idx);
      } else {
        selectedBatchIndexes.delete(idx);
      }
      updateClipButtonLabel();
    });

    const body = document.createElement('div');
    body.className = 'batch-item-body';

    const titleEl = document.createElement('div');
    titleEl.className = 'batch-item-title';
    titleEl.textContent = item.title;
    titleEl.title = item.title;

    const metaEl = document.createElement('div');
    metaEl.className = 'batch-item-meta';

    if (item.budget_text) {
      const bSpan = document.createElement('span');
      bSpan.className = 'batch-budget';
      bSpan.textContent = item.budget_text;
      metaEl.appendChild(bSpan);
    }
    if (item.bid_count !== null && item.bid_count !== undefined) {
      const cSpan = document.createElement('span');
      cSpan.textContent = `${item.bid_count}人已投递`;
      metaEl.appendChild(cSpan);
    }
    if (item.closed) {
      const stSpan = document.createElement('span');
      stSpan.className = 'batch-closed-tag';
      stSpan.textContent = '已完成';
      metaEl.appendChild(stSpan);
    }

    body.appendChild(titleEl);
    body.appendChild(metaEl);
    label.appendChild(cb);
    label.appendChild(body);
    container.appendChild(label);
  });

  updateClipButtonLabel();
}

function applyModeUI() {
  const switchBtn = $('switchModeBtn');
  if (batchItems.length >= 2) {
    switchBtn.classList.remove('hidden');
    switchBtn.textContent = isBatchMode ? '切换单页模式' : `切换批量模式(${batchItems.length})`;
  } else {
    switchBtn.classList.add('hidden');
  }

  if (isBatchMode) {
    $('batchPanel').classList.remove('hidden');
    renderBatchList();
  } else {
    $('batchPanel').classList.add('hidden');
    updateClipButtonLabel();
  }
}

async function extractActiveTab() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.id) {
      showStatus('error', '未找到当前活动标签页。');
      return;
    }

    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ['extractors.js'],
    });
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () =>
        typeof window.__bidscoutExtractPage === 'function' ? window.__bidscoutExtractPage() : null,
    });

    const extracted = results && results[0] && results[0].result ? results[0].result : null;
    if (!extracted || (!extracted.text && (!extracted.batchItems || !extracted.batchItems.length))) {
      showStatus('error', '未能读取当前页面文本，请刷新页面后重试。');
      return;
    }

    const detected = detectPlatform(tab.url);
    pageContext = {
      url: tab.url,
      title: extracted.title || tab.title || '',
      text: extracted.text || '',
      platform: detected,
      skills: Array.isArray(extracted.skills) ? extracted.skills : [],
      clientCountry: extracted.clientCountry || '',
      structured: Boolean(extracted.structured),
    };

    batchItems = Array.isArray(extracted.batchItems) ? extracted.batchItems : [];
    selectedBatchIndexes = new Set();
    batchItems.forEach((it, idx) => {
      // 默认自动勾选所有在招项目，自动跳过「已完成 / 已关闭」
      if (!it.closed) selectedBatchIndexes.add(idx);
    });
    isBatchMode = batchItems.length >= 2;

    // 小红书 / Reddit / GitHub 等社区主动拓客页面自动预选 community-outreach Skill
    if (['xiaohongshu', 'reddit', 'github_issues'].includes(detected)) {
      const skillSelect = $('skillSelect');
      const outreachOpt = Array.from(skillSelect.options).find((o) => o.value === 'community-outreach');
      if (outreachOpt) {
        skillSelect.value = 'community-outreach';
      }
    }

    $('platformBadge').textContent = isBatchMode
      ? `${platformLabel(pageContext.platform)} · 列表页`
      : platformLabel(pageContext.platform);
    $('charCount').textContent = isBatchMode
      ? `${batchItems.length} 条卡片`
      : `${pageContext.text.length} 字符`;
    $('pageTitle').textContent = pageContext.title || '（无标题）';
    $('pageUrl').textContent = pageContext.url;

    applyModeUI();
  } catch (err) {
    showStatus('error', `无法读取页面内容：${err.message || err}`);
  }
}

async function handleBatchImport() {
  const chosen = Array.from(selectedBatchIndexes)
    .sort((a, b) => a - b)
    .map((idx) => batchItems[idx])
    .filter(Boolean)
    .map((it) => ({
      platform: it.platform || pageContext.platform,
      title: it.title,
      description: it.description,
      url: it.url,
      budget_text: it.budget_text || undefined,
      bid_count: it.bid_count,
      client_country: it.client_country || undefined,
      skills: it.skills || [],
    }));

  if (!chosen.length) {
    showStatus('error', '请至少勾选 1 个项目再导入。');
    return;
  }

  const btn = $('clipBtn');
  const runAi = $('runAiCheckbox').checked;
  const applyL1 = $('batchL1Checkbox').checked;
  const notifyHighScore = $('notifyHighScoreCheckbox').checked;
  const skill = $('skillSelect').value;

  btn.disabled = true;
  btn.textContent = `⏳ 正在批量提交 ${chosen.length} 条项目...`;
  $('resultPanel').classList.add('hidden');
  $('batchResultCard').classList.add('hidden');
  showStatus('info', `⏳ 正在向 ${serverConfig.serverUrl} 提交 ${chosen.length} 条项目（自动去重中）...`);
  $('statusBox').scrollIntoView({ behavior: 'smooth', block: 'nearest' });

  try {
    const res = await fetch(`${serverConfig.serverUrl}/api/v1/jobs/import-batch`, {
      method: 'POST',
      headers: buildHeaders(),
      body: JSON.stringify({
        items: chosen,
        proposal_skill: skill || undefined,
        run_ai: runAi,
        apply_l1_filter: applyL1,
        notify_high_score: notifyHighScore,
      }),
    });

    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errBody = await res.json();
        if (errBody && errBody.detail) detail = String(errBody.detail);
      } catch {
        // ignore
      }
      throw new Error(detail);
    }

    const data = await res.json();
    hideStatus();

    const accepted = Number(data.accepted || 0);
    const skipped = Number(data.skipped_dup || 0);
    const total = Number(data.total || chosen.length);

    $('batchStatTotal').textContent = String(total);
    $('batchStatAccepted').textContent = String(accepted);
    $('batchStatSkipped').textContent = String(skipped);
    $('batchDashboardLink').href = serverConfig.serverUrl;

    if (accepted === 0) {
      $('batchResultTitle').textContent = 'ℹ️ 所选项目均已入库（已自动去重）';
      $('batchResultDesc').textContent =
        '本次勾选的项目此前都已同步到 BidScout，未产生重复记录与额外 AI Token 消耗。';
    } else if (data.async_processing) {
      $('batchResultTitle').textContent = `✅ 已接收 ${accepted} 条新项目，正在后台 AI 精筛`;
      $('batchResultDesc').textContent = notifyHighScore
        ? '系统正在后台执行「L1 规则初筛 → L2 省 Token 打分 → 高分单生成提案」，命中高分阈值的项目将在 10–30 秒内自动推送到群机器人并展示在工作台。'
        : '系统正在后台执行「L1 规则初筛 → L2 省 Token 打分 → 高分单生成提案」，约 10–30 秒后可在工作台查看完整结果。';
    } else {
      $('batchResultTitle').textContent = `✅ 已成功入库 ${accepted} 条新项目`;
      $('batchResultDesc').textContent = '项目已直接保存到 BidScout 数据库，点击右上角即可前往工作台查看。';
    }

    const card = $('batchResultCard');
    card.classList.remove('hidden');
    card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    showStatus(
      'error',
      `❌ 批量导入失败：${err.message || err}。请点击右上角 ⚙️ 核对服务地址（${serverConfig.serverUrl}）与 API Key 是否正确。`
    );
    $('statusBox').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } finally {
    updateClipButtonLabel();
  }
}

async function handleClipAndImport() {
  if (isBatchMode) {
    await handleBatchImport();
    return;
  }

  const btn = $('clipBtn');
  const runAi = $('runAiCheckbox').checked;
  const notifyHighScore = $('notifyHighScoreCheckbox').checked;
  const skill = $('skillSelect').value;

  btn.disabled = true;
  btn.textContent = runAi ? '⏳ 正在 AI 拆解并生成提案...' : '⏳ 正在保存入库...';
  hideStatus();
  $('resultPanel').classList.add('hidden');

  try {
    const res = await fetch(`${serverConfig.serverUrl}/api/v1/jobs/import`, {
      method: 'POST',
      headers: buildHeaders(),
      body: JSON.stringify({
        platform: pageContext.platform,
        title: pageContext.structured ? pageContext.title : '',
        description: pageContext.text,
        url: pageContext.url,
        client_country: pageContext.clientCountry || undefined,
        skills: pageContext.skills || [],
        proposal_skill: skill || undefined,
        run_ai: runAi,
        auto_extract: !pageContext.structured,
        notify_high_score: notifyHighScore,
      }),
    });

    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errBody = await res.json();
        if (errBody && errBody.detail) detail = String(errBody.detail);
      } catch {
        // ignore
      }
      throw new Error(detail);
    }

    const job = await res.json();
    showStatus('success', `✅ 已导入到 BidScout（ID #${job.id}）：${job.title}`);

    $('resultScore').textContent =
      job.match_score !== null && job.match_score !== undefined
        ? `AI ${job.match_score} 分`
        : '已入库';
    $('resultSkill').textContent = job.proposal_skill ? `Skill: ${job.proposal_skill}` : '未生成提案';
    $('openDashboardLink').href = serverConfig.serverUrl;
    $('resultSummary').textContent = job.summary_zh || '（未生成中文摘要）';
    $('resultProposal').value = job.proposal_en || '';

    const trans = (job.proposal_translation || job.proposal_zh || '').trim();
    if (trans) {
      $('resultTranslation').textContent = trans;
      $('translationBlock').classList.remove('hidden');
    } else {
      $('translationBlock').classList.add('hidden');
    }

    $('resultPanel').classList.remove('hidden');
  } catch (err) {
    showStatus(
      'error',
      `导入失败：${err.message || err}。请确认服务已启动且配置正确（${serverConfig.serverUrl}）`
    );
  } finally {
    updateClipButtonLabel();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  // 1. 优先同步绑定全部交互事件，避免被异步网络请求或页面提取阻塞导致点击无响应
  $('toggleAutoWatchBtn').addEventListener('click', () => {
    $('autoWatchPanel').classList.toggle('hidden');
    $('settingsPanel').classList.add('hidden');
  });

  $('toggleSettingsBtn').addEventListener('click', () => {
    $('settingsPanel').classList.toggle('hidden');
    $('autoWatchPanel').classList.add('hidden');
  });

  $('saveAutoWatchBtn').addEventListener('click', async () => {
    const saveBtn = $('saveAutoWatchBtn');
    const enabled = $('autoWatchEnabled').checked;
    const intervalMinutes = Math.max(10, Math.min(240, Number($('autoWatchInterval').value) || 20));
    const urls = ($('autoWatchUrls').value || '')
      .split(/\r?\n/)
      .map((u) => u.trim())
      .filter((u) => /^https?:\/\//i.test(u));

    const nextCfg = {
      enabled,
      intervalMinutes,
      urls,
      applyL1: $('batchL1Checkbox').checked,
      notifyHighScore: $('notifyHighScoreCheckbox').checked,
    };

    saveBtn.disabled = true;
    saveBtn.textContent = '保存中...';
    $('autoWatchStatusText').textContent = '⏳ 正在保存巡检配置...';

    try {
      // 先本地持久化配置，再通知 Service Worker 更新定时闹钟
      await chrome.storage.local.set({ autoWatchConfig: nextCfg });
      const resp = await chrome.runtime.sendMessage({
        type: 'SAVE_AUTO_WATCH',
        config: nextCfg,
      });
      $('toggleAutoWatchBtn').classList.toggle('is-active', Boolean(enabled));
      const okMsg = enabled
        ? `✅ 已保存并开启自动巡检（每 ${intervalMinutes} 分钟 + 随机抖动，共 ${urls.length} 个列表页）`
        : '✅ 已保存配置（自动巡检当前为关闭状态）';
      const finalMsg = resp && resp.ok ? okMsg : '⚠️ 配置已保存，但后台闹钟未确认，请刷新插件后重试。';
      $('autoWatchStatusText').textContent = finalMsg;
      showStatus(resp && resp.ok ? 'success' : 'error', finalMsg);
    } catch (err) {
      const errMsg = `❌ 后台巡检服务未就绪：${err && err.message ? err.message : err}（请到 chrome://extensions/ 刷新插件）`;
      $('autoWatchStatusText').textContent = errMsg;
      showStatus('error', errMsg);
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = '保存巡检设置';
    }
  });

  $('runAutoWatchNowBtn').addEventListener('click', async () => {
    const runBtn = $('runAutoWatchNowBtn');
    const urls = ($('autoWatchUrls').value || '')
      .split(/\r?\n/)
      .map((u) => u.trim())
      .filter((u) => /^https?:\/\//i.test(u));

    if (!urls.length) {
      const warn = '⚠️ 请先在上方填写至少 1 个以 http:// 或 https:// 开头的列表页 URL。';
      $('autoWatchStatusText').textContent = warn;
      showStatus('error', warn);
      return;
    }

    runBtn.disabled = true;
    runBtn.textContent = '⏳ 后台巡检中...';
    $('autoWatchStatusText').textContent = `⏳ 正在后台静默打开 ${urls.length} 个列表页提取项目（约 5–10 秒）...`;
    showStatus('info', `⏳ 已启动后台巡检（共 ${urls.length} 个页面），请稍候...`);

    try {
      const nextCfg = {
        enabled: $('autoWatchEnabled').checked,
        intervalMinutes: Math.max(10, Math.min(240, Number($('autoWatchInterval').value) || 20)),
        urls,
        applyL1: $('batchL1Checkbox').checked,
        notifyHighScore: $('notifyHighScoreCheckbox').checked,
      };
      await chrome.storage.local.set({ autoWatchConfig: nextCfg });
      await chrome.runtime.sendMessage({
        type: 'SAVE_AUTO_WATCH',
        config: nextCfg,
      });
      const resp = await chrome.runtime.sendMessage({ type: 'RUN_AUTO_WATCH_NOW' });
      const msg = (resp && resp.message) || '后台巡检完成';
      $('autoWatchStatusText').textContent = msg;
      showStatus(resp && resp.ok ? 'success' : 'error', msg);
    } catch (err) {
      const errText = `❌ 巡检触发失败：${err && err.message ? err.message : err}（请先到 chrome://extensions/ 刷新插件）`;
      $('autoWatchStatusText').textContent = errText;
      showStatus('error', errText);
    } finally {
      runBtn.disabled = false;
      runBtn.textContent = '▶ 立即巡检一次';
    }
  });

  $('saveSettingsBtn').addEventListener('click', async () => {
    const urlVal = ($('serverUrlInput').value || DEFAULT_SERVER_URL).trim().replace(/\/$/, '');
    const keyVal = ($('apiKeyInput').value || '').trim();
    await chrome.storage.local.set({ serverUrl: urlVal, apiKey: keyVal });
    serverConfig = { serverUrl: urlVal, apiKey: keyVal };
    $('settingsPanel').classList.add('hidden');
    showStatus('info', `已保存服务地址：${urlVal}`);
    await loadSkills();
  });

  $('switchModeBtn').addEventListener('click', () => {
    isBatchMode = !isBatchMode;
    applyModeUI();
  });

  $('selectOpenBtn').addEventListener('click', () => {
    selectedBatchIndexes = new Set();
    batchItems.forEach((it, idx) => {
      if (!it.closed) selectedBatchIndexes.add(idx);
    });
    renderBatchList();
  });

  $('filterLowBidBtn').addEventListener('click', () => {
    selectedBatchIndexes = new Set();
    batchItems.forEach((it, idx) => {
      if (!it.closed && (it.bid_count === null || it.bid_count === undefined || it.bid_count <= 50)) {
        selectedBatchIndexes.add(idx);
      }
    });
    renderBatchList();
  });

  $('clearSelectBtn').addEventListener('click', () => {
    selectedBatchIndexes = new Set();
    renderBatchList();
  });

  $('notifyHighScoreCheckbox').addEventListener('change', async (e) => {
    await chrome.storage.local.set({ notifyHighScore: Boolean(e.target.checked) });
  });

  $('clipBtn').addEventListener('click', handleClipAndImport);

  $('copyProposalBtn').addEventListener('click', async () => {
    const text = $('resultProposal').value.trim();
    if (!text) return;
    await navigator.clipboard.writeText(text);
    const btn = $('copyProposalBtn');
    btn.textContent = '✅ 已复制';
    setTimeout(() => {
      btn.textContent = '📋 一键复制';
    }, 1800);
  });

  // 2. 后台加载配置、Skill 列表与当前标签页内容（不阻塞按钮交互）
  loadSettings().then(() => {
    loadSkills();
    extractActiveTab();
  });
});
