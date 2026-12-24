/**
 * BidScout Chrome 插件共享页面提取模块。
 *
 * 供 popup.js（手动剪藏/批量导入）与 background.js（后台定时自动巡检）共用，
 * 注入目标标签页后调用 window.__bidscoutExtractPage() 返回结构化结果。
 */

window.__bidscoutExtractPage = function extractBidScoutPage() {
  const host = (location.hostname || '').toLowerCase();
  const origin = location.origin || '';
  const bodyTextRaw = (document.body && document.body.innerText ? document.body.innerText : '').trim();

  const toAbsUrl = (href) => {
    if (!href) return '';
    try {
      return new URL(href, origin).href;
    } catch {
      return '';
    }
  };

  /**
   * 检测当前页面是否命中验证码、反机器人拦截或登录墙。
   * 仅当未提取到有效项目卡片时用于安全熔断（绝不尝试绕过验证码）。
   */
  const detectBlocked = (txt) => {
    const lower = (txt || '').toLowerCase();
    if (
      lower.includes('verify you are human') ||
      lower.includes('checking your browser') ||
      lower.includes('just a moment') ||
      document.querySelector('iframe[src*="turnstile"], iframe[src*="recaptcha"], iframe[src*="hcaptcha"]')
    ) {
      return '检测到人机验证/反机器人页面，已自动暂停巡检';
    }
    if (
      (txt.includes('安全验证') || txt.includes('滑动验证') || txt.includes('行为验证')) &&
      txt.length < 1500
    ) {
      return '检测到安全验证弹窗，已自动暂停巡检';
    }
    return '';
  };

  // 1. 猿急送多项目列表页识别器
  if (host.includes('yuanjisong.com')) {
    const cards = [];
    const seenKeys = new Set();

    const allDivs = Array.from(document.querySelectorAll('div, li, article, section'));
    const candidateCards = allDivs.filter((el) => {
      const txt = (el.innerText || '').trim();
      if (txt.length < 40 || txt.length > 2200) return false;
      const hasPrice = /¥\s*\d+/.test(txt);
      const hasBid = /\d+\s*人已投递/.test(txt);
      const hasDesc = txt.includes('描述：') || txt.includes('工时：') || txt.includes('项目制');
      if (!(hasPrice && (hasBid || hasDesc))) return false;
      const priceMatches = txt.match(/¥\s*\d+/g) || [];
      return priceMatches.length === 1;
    });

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
        text: bodyTextRaw.slice(0, 6500),
        skills: ['猿急送'],
        clientCountry: '中国',
        structured: true,
        batchItems: cards.slice(0, 40),
        blocked: false,
        blockedReason: '',
      };
    }
  }

  // 2. Upwork 列表页识别器（兼容 Find Work 首页 Best matches / Most recent 与搜索结果页）
  if (host.includes('upwork.com')) {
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
          text: bodyTextRaw.slice(0, 6500),
          skills: [],
          clientCountry: '',
          structured: true,
          batchItems: cards.slice(0, 40),
          blocked: false,
          blockedReason: '',
        };
      }
    }
  }

  // 3. 小红书笔记详情页定向 DOM 结构化提取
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
        blocked: false,
        blockedReason: '',
      };
    }
  }

  // 4. 通用单页文本提取（并检测是否遭遇人机验证拦截）
  const blockedReason = detectBlocked(bodyTextRaw);
  const h1 = document.querySelector('h1');
  const heading = h1 && h1.innerText ? h1.innerText.trim() : '';
  return {
    title: heading || document.title || '',
    text: bodyTextRaw.slice(0, 6500),
    skills: [],
    clientCountry: '',
    structured: false,
    batchItems: [],
    blocked: Boolean(blockedReason),
    blockedReason,
  };
};
