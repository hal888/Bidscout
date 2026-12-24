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
  const stored = await chrome.storage.local.get(['serverUrl', 'apiKey', 'notifyHighScore']);
  serverConfig.serverUrl = (stored.serverUrl || DEFAULT_SERVER_URL).replace(/\/$/, '');
  serverConfig.apiKey = (stored.apiKey || '').trim();
  $('serverUrlInput').value = serverConfig.serverUrl;
  $('apiKeyInput').value = serverConfig.apiKey;
  // 默认开启高分同步推送，并记住用户上次的勾选偏好
  $('notifyHighScoreCheckbox').checked =
    stored.notifyHighScore === undefined ? true : Boolean(stored.notifyHighScore);
}

async function loadSkills() {
  const select = $('skillSelect');
  try {
    const res = await fetch(`${serverConfig.serverUrl}/api/v1/skills`, {
      headers: buildHeaders(),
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
    // 服务暂未启动时保持默认下拉选项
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

    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        const host = (location.hostname || '').toLowerCase();
        const origin = location.origin || '';

        const toAbsUrl = (href) => {
          if (!href) return '';
          try {
            return new URL(href, origin).href;
          } catch {
            return '';
          }
        };

        // 1. 猿急送多项目列表页识别器（匹配 /job 或包含多个「人已投递 / ¥」卡片的列表页）
        if (host.includes('yuanjisong.com')) {
          const cards = [];
          const seenKeys = new Set();

          // 通过查找包含「人已投递」或「¥xxx元」的卡片根节点，兼容不同前端样式版本
          const allDivs = Array.from(document.querySelectorAll('div, li, article, section'));
          const candidateCards = allDivs.filter((el) => {
            const txt = (el.innerText || '').trim();
            if (txt.length < 40 || txt.length > 2200) return false;
            const hasPrice = /¥\s*\d+/.test(txt);
            const hasBid = /\d+\s*人已投递/.test(txt);
            const hasDesc = txt.includes('描述：') || txt.includes('工时：') || txt.includes('项目制');
            if (!(hasPrice && (hasBid || hasDesc))) return false;
            // 确保只取最内层独立项目卡片（不含多个价格块）
            const priceMatches = txt.match(/¥\s*\d+/g) || [];
            return priceMatches.length === 1;
          });

          // 剔除父子嵌套中多余的外层容器，保留最紧凑的卡片节点
          const leafCards = candidateCards.filter(
            (el) => !candidateCards.some((other) => other !== el && el.contains(other))
          );

          for (const card of leafCards) {
            const rawText = (card.innerText || '').trim();
            const lines = rawText
              .split('\n')
              .map((l) => l.trim())
              .filter(Boolean);
            if (!lines.length) continue;

            // 提取详情链接（优先匹配 /job/ 数字链接）
            const links = Array.from(card.querySelectorAll('a[href]'));
            let detailUrl = '';
            let linkTitle = '';
            for (const a of links) {
              const abs = toAbsUrl(a.getAttribute('href'));
              if (/\/job\/\d+/i.test(abs)) {
                detailUrl = abs;
                const t = (a.innerText || '').trim();
                if (t.length >= 2 && !/投递|已完成|查看/.test(t)) {
                  linkTitle = t;
                }
                break;
              }
            }

            const title =
              linkTitle ||
              lines.find(
                (l) =>
                  l.length >= 2 &&
                  !/^\d+\s*人已投递$/.test(l) &&
                  !/^¥\s*\d+/.test(l) &&
                  !/^(项目制|工时|描述：|投递职位|已完成)/.test(l)
              ) ||
              lines[0];

            const budgetMatch = rawText.match(/¥\s*\d+(?:\.\d+)?\s*元?/);
            const budgetText = budgetMatch ? budgetMatch[0].replace(/\s+/g, '') : '';

            const bidMatch = rawText.match(/(\d+)\s*人已投递/);
            const bidCount = bidMatch ? parseInt(bidMatch[1], 10) : null;

            const closed =
              /(?:^|\n)\s*(?:已完成|已关闭|已结束|暂停招募)\s*(?:$|\n)/.test(rawText) ||
              Array.from(card.querySelectorAll('button, a, span')).some((el) =>
                /^(已完成|已关闭|已结束)$/.test((el.innerText || '').trim())
              );

            const key = detailUrl || `${title}|${budgetText}`;
            if (seenKeys.has(key)) continue;
            seenKeys.add(key);

            const skills = ['猿急送'];
            if (rawText.includes('全国远程') || rawText.includes('远程')) skills.push('远程');
            if (rawText.includes('项目制')) skills.push('项目制');

            cards.push({
              platform: 'yuanjisong',
              title: title.slice(0, 180),
              description: rawText.slice(0, 3000),
              url: detailUrl || location.href,
              budget_text: budgetText,
              bid_count: bidCount,
              client_country: '中国',
              skills,
              closed,
            });
          }

          if (cards.length >= 2) {
            return {
              title: document.title || '猿急送项目列表',
              text: (document.body.innerText || '').trim().slice(0, 6500),
              skills: ['猿急送'],
              clientCountry: '中国',
              structured: true,
              batchItems: cards.slice(0, 40),
            };
          }
        }

        // 2. Upwork 列表页识别器（兼容 Find Work 首页 Best matches / Most recent 与搜索结果页）
        if (host.includes('upwork.com')) {
          // 策略 A：显式 Upwork 卡片容器（覆盖新版 air3-card-section、job_feed_tile 与经典 JobTile）
          let tiles = Array.from(
            document.querySelectorAll(
              'article[data-test="JobTile"], section[data-test="JobTile"], section[data-ev-sublocation*="job_feed"], section.job-tile, div[data-test="job-tile-list"] > section, div[data-test="job-tile-list"] > article, section.air3-card-section'
            )
          ).filter((el) => {
            const txt = (el.innerText || '').trim();
            if (txt.length < 60 || txt.length > 4000) return false;
            return (
              /Posted\s+/i.test(txt) ||
              /Proposals\s*:/i.test(txt) ||
              Boolean(el.querySelector('a[href*="/jobs/"]'))
            );
          });

          // 策略 B：兜底通过页面叶节点特征（同时含 Posted 与 Hourly/Fixed/Proposals）自动定位卡片
          if (tiles.length < 2) {
            const allBlocks = Array.from(document.querySelectorAll('section, article, li, div'));
            const candidates = allBlocks.filter((el) => {
              const txt = (el.innerText || '').trim();
              if (txt.length < 80 || txt.length > 3500) return false;
              const postedMatches = txt.match(/\bPosted\s+(?:\d+\s+\w+\s+ago|yesterday|just now)/gi) || [];
              if (postedMatches.length !== 1) return false;
              return /(?:Hourly|Fixed[- ]price|Est\.\s*budget|Proposals\s*:|Payment\s+(?:verified|unverified))/i.test(txt);
            });
            tiles = candidates.filter(
              (el) => !candidates.some((other) => other !== el && el.contains(other))
            );
          }

          // 剔除父子嵌套的外层容器
          tiles = tiles.filter((el) => !tiles.some((other) => other !== el && el.contains(other)));

          const parseProposalsCount = (txt) => {
            if (/Proposals\s*:\s*Less than 5/i.test(txt)) return 3;
            const rangeM = txt.match(/Proposals\s*:\s*(\d+)\s*to\s*(\d+)/i);
            if (rangeM) return Math.round((parseInt(rangeM[1], 10) + parseInt(rangeM[2], 10)) / 2);
            const plusM = txt.match(/Proposals\s*:\s*(\d+)\s*\+/i);
            if (plusM) return parseInt(plusM[1], 10);
            const numM = txt.match(/Proposals\s*:\s*(\d+)/i);
            if (numM) return parseInt(numM[1], 10);
            return null;
          };

          if (tiles.length >= 2) {
            const cards = [];
            const seen = new Set();
            for (const tile of tiles) {
              const rawText = (tile.innerText || '').trim();
              const lines = rawText
                .split('\n')
                .map((l) => l.trim())
                .filter(Boolean);

              // 提取标题：优先取 /jobs/ 链接或 h2/h3/h4，兜底取 Posted 之后的第一个正文标题行
              const link = tile.querySelector('a[href*="/jobs/"]');
              const headingEl = tile.querySelector('h2, h3, h4, [data-test="job-tile-title"]');
              let title =
                (link && link.innerText ? link.innerText.trim() : '') ||
                (headingEl && headingEl.innerText ? headingEl.innerText.trim() : '');
              if (!title) {
                title =
                  lines.find(
                    (l) =>
                      l.length >= 6 &&
                      !/^Posted\s+/i.test(l) &&
                      !/^(Hourly|Fixed|Proposals|Payment|Est\.|more$|less$|Hiring Now|Apply now)/i.test(l)
                  ) || '';
              }
              if (!title) continue;

              // 提取详情链接（支持 a[href*="/jobs/"] 或 data-ev-job-uid）
              let detailUrl = link ? toAbsUrl(link.getAttribute('href')) : '';
              if (!detailUrl) {
                const jobUid =
                  tile.getAttribute('data-ev-job-uid') ||
                  tile.getAttribute('data-job-uid') ||
                  '';
                if (jobUid) {
                  detailUrl = `https://www.upwork.com/jobs/~02${jobUid}`;
                }
              }

              const dedupKey = detailUrl || title.toLowerCase();
              if (seen.has(dedupKey)) continue;
              seen.add(dedupKey);

              const budgetMatch =
                rawText.match(/Hourly:\s*\$[\d,.]+(?:\s*[-–—]\s*\$[\d,.]+)?/i) ||
                rawText.match(/(?:Est\.\s*budget|Fixed[- ]price)[^•\n]{0,20}\$[\d,.]+(?:\s*[-–—]\s*\$[\d,.]+)?/i) ||
                rawText.match(/\$[\d,.]+(?:\s*[-–—]\s*\$[\d,.]+)?(?:\/hr)?/i);

              const skillNodes = Array.from(
                tile.querySelectorAll(
                  '[data-test="token"], [data-test="attr-item"], button[data-test="token"], a.air3-token, span.air3-token, button.air3-token'
                )
              );
              const skills = Array.from(
                new Set(
                  skillNodes
                    .map((n) => (n.innerText || '').trim())
                    .filter((s) => s.length > 0 && s.length <= 40)
                )
              ).slice(0, 12);

              const countryEl = tile.querySelector(
                '[data-test="client-country"], [data-test="location"], [data-test="job-location"]'
              );
              let clientCountry = countryEl && countryEl.innerText ? countryEl.innerText.trim() : '';
              if (!clientCountry) {
                const spentCountry = rawText.match(/\$[\d.]+[KMB]?\+?\s*spent\s+([A-Za-z][A-Za-z\s]{1,28})/i);
                if (spentCountry) clientCountry = spentCountry[1].split('\n')[0].trim();
              }

              cards.push({
                platform: 'upwork',
                title: title.slice(0, 200),
                description: rawText.slice(0, 3000),
                url: detailUrl || location.href,
                budget_text: budgetMatch ? budgetMatch[0].trim() : '',
                bid_count: parseProposalsCount(rawText),
                client_country: clientCountry,
                skills,
                closed: false,
              });
            }
            if (cards.length >= 2) {
              return {
                title: document.title || 'Upwork 项目列表',
                text: (document.body.innerText || '').trim().slice(0, 6500),
                skills: [],
                clientCountry: '',
                structured: true,
                batchItems: cards.slice(0, 40),
              };
            }
          }
        }

        // 3. 小红书笔记详情页定向 DOM 结构化提取（零封号，支持标题/正文/话题标签/作者/IP属地）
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

          const noteTitle = pickText(['#detail-title', '.note-content .title', 'div.title']);
          const noteDesc = pickText(['#detail-desc', '.note-content .desc', '.note-text']);
          const author = pickText(['.author-wrapper .username', '.user-name', '.author-name']);
          const dateLoc = pickText(['.bottom-container .date', '.note-content .date', '.date']);

          const tagEls = Array.from(
            document.querySelectorAll('#detail-desc a.tag, .note-content a.tag, a[id="hash-tag"]')
          );
          const tags = Array.from(
            new Set(
              tagEls
                .map((el) => (el.innerText || '').replace(/^#/, '').trim())
                .filter((t) => t.length > 0 && t.length <= 32)
            )
          ).slice(0, 10);

          let ipLocation = '';
          if (dateLoc) {
            const parts = dateLoc.split(/\s+/).filter(Boolean);
            const lastPart = parts[parts.length - 1] || '';
            if (lastPart && !/\d/.test(lastPart) && lastPart.length <= 12) {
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
              batchItems: [],
            };
          }
        }

        // 4. 通用单页文本提取
        const h1 = document.querySelector('h1');
        const heading = h1 && h1.innerText ? h1.innerText.trim() : '';
        const bodyText = (document.body && document.body.innerText ? document.body.innerText : '').trim();
        return {
          title: heading || document.title || '',
          text: bodyText.slice(0, 6500),
          skills: [],
          clientCountry: '',
          structured: false,
          batchItems: [],
        };
      },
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
  hideStatus();
  $('resultPanel').classList.add('hidden');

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
    showStatus('success', `✅ ${data.message}`);
  } catch (err) {
    showStatus(
      'error',
      `批量导入失败：${err.message || err}。请确认服务地址与 API Key 正确（${serverConfig.serverUrl}）`
    );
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
});
