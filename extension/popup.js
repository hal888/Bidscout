const DEFAULT_SERVER_URL = 'http://127.0.0.1:8080';

let pageContext = {
  url: '',
  title: '',
  text: '',
  platform: 'manual',
};

let serverConfig = {
  serverUrl: DEFAULT_SERVER_URL,
  apiKey: '',
};

const $ = (id) => document.getElementById(id);

function detectPlatform(url) {
  const lower = (url || '').toLowerCase();
  if (lower.includes('upwork.com')) return 'upwork';
  if (lower.includes('yuanjisong.com')) return 'yuanjisong';
  if (lower.includes('freelancer.com')) return 'freelancer';
  if (lower.includes('eleduck.com')) return 'eleduck';
  return 'manual';
}

function platformLabel(plat) {
  const map = {
    upwork: 'Upwork',
    yuanjisong: '猿急送',
    freelancer: 'Freelancer',
    eleduck: '电鸭社区',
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
  const stored = await chrome.storage.local.get(['serverUrl', 'apiKey']);
  serverConfig.serverUrl = (stored.serverUrl || DEFAULT_SERVER_URL).replace(/\/$/, '');
  serverConfig.apiKey = (stored.apiKey || '').trim();
  $('serverUrlInput').value = serverConfig.serverUrl;
  $('apiKeyInput').value = serverConfig.apiKey;
}

async function loadSkills() {
  const select = $('skillSelect');
  try {
    const res = await fetch(`${serverConfig.serverUrl}/api/v1/skills`, {
      headers: buildHeaders(),
      cache: 'no-store',
    });
    if (!res.ok) return;
    const data = await res.json();
    select.innerHTML = '';
    (data.items || []).forEach((item) => {
      const opt = document.createElement('option');
      opt.value = item.name;
      opt.textContent = item.is_active ? `${item.name}（默认）` : item.name;
      if (item.is_active) opt.selected = true;
      select.appendChild(opt);
    });
  } catch {
    // 若本地服务未启动，保留默认选项并在点击导入时给出清晰提示
  }
}

async function extractActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id || !tab.url || !tab.url.startsWith('http')) {
    $('platformBadge').textContent = '不支持';
    $('pageTitle').textContent = '请在 Upwork / 猿急送 / Freelancer 等项目详情页打开此插件';
    $('clipBtn').disabled = true;
    return;
  }

  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        const h1 = document.querySelector('h1');
        const heading = h1 && h1.innerText ? h1.innerText.trim() : '';
        const bodyText = (document.body && document.body.innerText ? document.body.innerText : '').trim();
        return {
          title: heading || document.title || '',
          text: bodyText.slice(0, 6500),
        };
      },
    });
    const extracted = results && results[0] && results[0].result ? results[0].result : null;
    if (!extracted || !extracted.text) {
      showStatus('error', '未能读取当前页面文本，请刷新页面后重试。');
      return;
    }

    pageContext = {
      url: tab.url,
      title: extracted.title || tab.title || '',
      text: extracted.text,
      platform: detectPlatform(tab.url),
    };

    $('platformBadge').textContent = platformLabel(pageContext.platform);
    $('charCount').textContent = `${pageContext.text.length} 字符`;
    $('pageTitle').textContent = pageContext.title || '（无标题）';
    $('pageUrl').textContent = pageContext.url;
    $('clipBtn').disabled = false;
  } catch (err) {
    showStatus('error', `无法读取页面内容：${err.message || err}`);
  }
}

async function handleClipAndImport() {
  const btn = $('clipBtn');
  const runAi = $('runAiCheckbox').checked;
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
        title: '',
        description: pageContext.text,
        url: pageContext.url,
        proposal_skill: skill || undefined,
        run_ai: runAi,
        auto_extract: true,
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
      `导入失败：${err.message || err}。请确认本地已启动 python -m src.web（${serverConfig.serverUrl}）`
    );
  } finally {
    btn.disabled = false;
    btn.textContent = '⚡ 一键导入并生成提案';
  }
}

document.addEventListener('DOMContentLoaded', async () => {
  await loadSettings();
  await Promise.all([loadSkills(), extractActiveTab()]);

  $('toggleSettingsBtn').addEventListener('click', () => {
    $('settingsPanel').classList.toggle('hidden');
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
});

