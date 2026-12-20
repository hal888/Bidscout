const DEFAULT_SERVER_URL = 'http://127.0.0.1:8080';

let pageContext = {
  url: '',
  title: '',
  text: '',
  platform: 'manual',
  skills: [],
  clientCountry: '',
};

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
        const host = (location.hostname || '').toLowerCase();
        // 小红书笔记详情页专属 DOM 精准提取（标题、正文、话题标签、作者、IP属地）
        if (host.includes('xiaohongshu.com')) {
          const pickText = (selectors) => {
            for (const sel of selectors) {
              const el = document.querySelector(sel);
              if (el && el.innerText && el.innerText.trim()) {
                return el.innerText.trim();
              }
            }
            return '';
          };
          const noteTitle = pickText(['#detail-title', '.note-content .title', 'h1']);
          const noteDesc = pickText(['#detail-desc', '.note-content .desc', '.note-text']);
          const author = pickText(['.author-wrapper .username', '.info .username', '.username']);
          const dateLoc = pickText(['.bottom-container .date', '.date']);
          const tagNodes = Array.from(document.querySelectorAll('#detail-desc a.tag, a#hash-tag, a.tag'));
          const tags = Array.from(
            new Set(
              tagNodes
                .map((n) => (n.innerText || '').replace(/^#/, '').trim())
                .filter((t) => t && t.length <= 24)
            )
          ).slice(0, 8);

          // 尝试从底部日期行提取 IP 属地（如 "2026-12-20 上海" / "昨天 12:30 广东"）
          let ipLocation = '';
          if (dateLoc) {
            const parts = dateLoc.trim().split(/\s+/);
            const lastPart = parts[parts.length - 1] || '';
            if (lastPart && !/\d|:|-/.test(lastPart) && lastPart.length <= 10) {
              ipLocation = lastPart;
            }
          }

          if (noteTitle || noteDesc) {
            const lines = [];
            if (author) lines.push(`作者：${author}`);
            if (dateLoc) lines.push(`发布与属地：${dateLoc}`);
            if (noteTitle) lines.push(`标题：${noteTitle}`);
            if (noteDesc) lines.push(`正文：\n${noteDesc}`);
            return {
              title: noteTitle || noteDesc.split('\n')[0].slice(0, 80) || document.title || '',
              text: lines.join('\n').slice(0, 6500),
              skills: ['小红书', ...tags],
              clientCountry: ipLocation,
              structured: true,
            };
          }
        }

        const h1 = document.querySelector('h1');
        const heading = h1 && h1.innerText ? h1.innerText.trim() : '';
        const bodyText = (document.body && document.body.innerText ? document.body.innerText : '').trim();
        return {
          title: heading || document.title || '',
          text: bodyText.slice(0, 6500),
          skills: [],
          clientCountry: '',
          structured: false,
        };
      },
    });
    const extracted = results && results[0] && results[0].result ? results[0].result : null;
    if (!extracted || !extracted.text) {
      showStatus('error', '未能读取当前页面文本，请刷新页面后重试。');
      return;
    }

    const detected = detectPlatform(tab.url);
    pageContext = {
      url: tab.url,
      title: extracted.title || tab.title || '',
      text: extracted.text,
      platform: detected,
      skills: Array.isArray(extracted.skills) ? extracted.skills : [],
      clientCountry: extracted.clientCountry || '',
      structured: Boolean(extracted.structured),
    };

    // 小红书 / Reddit / GitHub 等社区主动拓客页面自动预选 community-outreach Skill
    if (['xiaohongshu', 'reddit', 'github_issues'].includes(detected)) {
      const skillSelect = $('skillSelect');
      const outreachOpt = Array.from(skillSelect.options).find((o) => o.value === 'community-outreach');
      if (outreachOpt) {
        skillSelect.value = 'community-outreach';
      }
    }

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
        title: pageContext.structured ? pageContext.title : '',
        description: pageContext.text,
        url: pageContext.url,
        client_country: pageContext.clientCountry || undefined,
        skills: pageContext.skills || [],
        proposal_skill: skill || undefined,
        run_ai: runAi,
        auto_extract: !pageContext.structured,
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

