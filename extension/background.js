/**
 * BidScout Chrome 插件后台定时自动巡检 Service Worker（Manifest V3）。
 *
 * 核心能力：
 * 1. 基于 chrome.alarms 定时唤醒（附带 0-3 分钟随机抖动，模拟自然人工浏览频率）；
 * 2. 后台静默打开非激活标签页（active: false，不抢焦点）→ 等待 SPA 渲染 → 注入 extractors.js
 *    提取列表页在招卡片 → 调用 BidScout /api/v1/jobs/import-batch 去重与 AI 精筛 → 自动关闭临时标签页；
 * 3. 安全风控底线：一旦检测到人机验证/安全验证页面，立即暂停定时巡检并发送桌面通知提醒人工处理，
 *    绝不尝试绕过验证码或高频重试。
 */

const ALARM_NAME = 'bidscout_auto_watch';
const DEFAULT_SERVER_URL = 'http://127.0.0.1:18080';
const DEFAULT_AUTO_WATCH = {
  enabled: false,
  intervalMinutes: 20,
  urls: ['https://www.yuanjisong.com/job'],
  applyL1: true,
  notifyHighScore: true,
};

let isRunningWatch = false;

/** 延时辅助函数 */
function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** 格式化当前本地时间为 HH:MM:SS */
function formatNowTime() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** 读取服务端与定时巡检配置 */
async function loadAllConfig() {
  const stored = await chrome.storage.local.get([
    'serverUrl',
    'apiKey',
    'autoWatchConfig',
    'autoWatchStatus',
  ]);
  const serverUrl = (stored.serverUrl || DEFAULT_SERVER_URL).trim().replace(/\/$/, '');
  const apiKey = (stored.apiKey || '').trim();
  const autoWatch = {
    ...DEFAULT_AUTO_WATCH,
    ...(stored.autoWatchConfig || {}),
  };
  autoWatch.intervalMinutes = Math.max(10, Math.min(240, Number(autoWatch.intervalMinutes) || 20));
  autoWatch.urls = Array.isArray(autoWatch.urls)
    ? autoWatch.urls.map((u) => String(u || '').trim()).filter((u) => /^https?:\/\//i.test(u))
    : [];
  return { serverUrl, apiKey, autoWatch, autoWatchStatus: stored.autoWatchStatus || null };
}

/** 根据配置安排下一次带随机抖动的定时巡检闹钟 */
async function scheduleNextAlarm(autoWatch) {
  await chrome.alarms.clear(ALARM_NAME);
  if (!autoWatch.enabled || autoWatch.urls.length === 0) {
    return;
  }
  // 附带 0 ~ 3 分钟随机抖动，避免固定整点机械节奏
  const jitter = Math.random() * 3;
  const delayInMinutes = Math.max(10, autoWatch.intervalMinutes + jitter);
  chrome.alarms.create(ALARM_NAME, { delayInMinutes });
}

/** 等待指定标签页加载完成（先查当前状态防竞态，最多等待 timeoutMs） */
function waitTabLoaded(tabId, timeoutMs = 20000) {
  return new Promise((resolve) => {
    let finished = false;
    const done = (ok) => {
      if (finished) return;
      finished = true;
      chrome.tabs.onUpdated.removeListener(onUpdated);
      chrome.tabs.onRemoved.removeListener(onRemoved);
      clearTimeout(timer);
      resolve(ok);
    };

    const onUpdated = (updatedTabId, info) => {
      if (updatedTabId === tabId && info.status === 'complete') {
        done(true);
      }
    };
    const onRemoved = (removedTabId) => {
      if (removedTabId === tabId) {
        done(false);
      }
    };
    const timer = setTimeout(() => done(true), timeoutMs);

    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.onRemoved.addListener(onRemoved);

    // 防止在注册监听器前标签页已完成加载导致白等超时
    chrome.tabs.get(tabId, (tab) => {
      if (chrome.runtime.lastError) {
        done(false);
        return;
      }
      if (tab && tab.status === 'complete') {
        done(true);
      }
    });
  });
}

/** 发送浏览器桌面提醒（如遇验证码自动暂停） */
function sendDesktopNotice(title, message) {
  try {
    chrome.notifications.create({
      type: 'basic',
      iconUrl: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
      title,
      message,
    });
  } catch {
    // 忽略通知权限异常
  }
}

/** 在后台静默打开单个列表页并提取项目卡片，结束后自动关闭临时标签页 */
async function inspectSingleUrlInBackground(targetUrl) {
  let tabId = null;
  try {
    const tab = await chrome.tabs.create({ url: targetUrl, active: false });
    tabId = tab.id;
    if (!tabId) {
      return { ok: false, error: '无法创建后台标签页' };
    }

    const loaded = await waitTabLoaded(tabId, 25000);
    if (!loaded) {
      return { ok: false, error: '后台标签页提前关闭' };
    }

    // 额外等待前端框架（Vue / React）异步渲染项目列表
    await sleep(3500);

    await chrome.scripting.executeScript({
      target: { tabId },
      files: ['extractors.js'],
    });
    const execResults = await chrome.scripting.executeScript({
      target: { tabId },
      func: () =>
        typeof window.__bidscoutExtractPage === 'function' ? window.__bidscoutExtractPage() : null,
    });

    const extracted = execResults && execResults[0] ? execResults[0].result : null;
    if (!extracted) {
      return { ok: false, error: '未能从页面提取到结构化数据' };
    }
    return { ok: true, extracted };
  } catch (err) {
    return { ok: false, error: err && err.message ? err.message : String(err) };
  } finally {
    if (tabId !== null) {
      try {
        await chrome.tabs.remove(tabId);
      } catch {
        // 标签页可能已被用户手动关闭
      }
    }
  }
}

/** 执行一整轮后台自动巡检（串行低频访问，避免并发轰炸） */
async function runAutoWatchOnce(triggerSource = 'alarm') {
  if (isRunningWatch) {
    return { ok: false, message: '上一轮自动巡检仍在执行中，请稍候。' };
  }

  isRunningWatch = true;
  const { serverUrl, apiKey, autoWatch } = await loadAllConfig();
  const headers = { 'Content-Type': 'application/json' };
  if (apiKey) headers['X-API-Key'] = apiKey;

  let totalScanned = 0;
  let totalAccepted = 0;
  let totalSkipped = 0;
  const errors = [];
  let blockedPaused = false;

  try {
    if (!autoWatch.urls.length) {
      return { ok: false, message: '未配置任何巡检列表页 URL。' };
    }

    for (let i = 0; i < autoWatch.urls.length; i += 1) {
      const targetUrl = autoWatch.urls[i];
      if (i > 0) {
        await sleep(3000);
      }

      const res = await inspectSingleUrlInBackground(targetUrl);
      if (!res.ok) {
        errors.push(`${targetUrl}: ${res.error}`);
        continue;
      }

      const extracted = res.extracted;
      // 安全风控底线：检测到验证码或人机挑战立即暂停自动巡检并提醒用户
      if (extracted.blocked) {
        blockedPaused = true;
        const pausedCfg = { ...autoWatch, enabled: false };
        await chrome.storage.local.set({ autoWatchConfig: pausedCfg });
        await chrome.alarms.clear(ALARM_NAME);
        sendDesktopNotice(
          'BidScout 自动巡检已暂停',
          `${extracted.blockedReason}（${targetUrl}），请手动打开页面确认后再重新开启。`
        );
        errors.push(`${targetUrl}: ${extracted.blockedReason}`);
        break;
      }

      const openItems = (extracted.batchItems || []).filter((it) => !it.closed);
      if (!openItems.length) {
        continue;
      }
      totalScanned += openItems.length;

      // 提交到 BidScout 后端异步批量导入接口（自动去重 + L1/L2 省 Token 精筛 + 高分推送）
      const apiResp = await fetch(`${serverUrl}/api/v1/jobs/import-batch`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          items: openItems.map((it) => ({
            platform: it.platform,
            title: it.title,
            description: it.description,
            url: it.url,
            budget_text: it.budget_text || undefined,
            bid_count: it.bid_count,
            client_country: it.client_country || undefined,
            skills: it.skills || [],
          })),
          run_ai: true,
          apply_l1_filter: Boolean(autoWatch.applyL1),
          notify_high_score: Boolean(autoWatch.notifyHighScore),
        }),
      });

      if (!apiResp.ok) {
        errors.push(`${targetUrl}: 后端返回 HTTP ${apiResp.status}`);
        continue;
      }
      const apiData = await apiResp.json();
      totalAccepted += Number(apiData.accepted || 0);
      totalSkipped += Number(apiData.skipped_dup || 0);
    }

    const summaryText = blockedPaused
      ? `⚠️ ${formatNowTime()} 检测到安全验证，已自动暂停巡检`
      : errors.length > 0 && totalScanned === 0
        ? `❌ ${formatNowTime()} 巡检失败：${errors[0]}`
        : `✅ ${formatNowTime()} 巡检完成（${triggerSource === 'manual' ? '手动' : '定时'}）：扫描 ${totalScanned} 条，新增 ${totalAccepted} 条，跳过重复 ${totalSkipped} 条`;

    const statusObj = {
      lastRunAt: formatNowTime(),
      summary: summaryText,
      totalScanned,
      totalAccepted,
      totalSkipped,
      errors,
      pausedByCaptcha: blockedPaused,
    };
    await chrome.storage.local.set({ autoWatchStatus: statusObj });
    return { ok: !blockedPaused && errors.length === 0, message: summaryText, status: statusObj };
  } finally {
    isRunningWatch = false;
    // 若未因验证码暂停，重新安排下一轮带随机抖动的闹钟
    const latest = await loadAllConfig();
    if (latest.autoWatch.enabled) {
      await scheduleNextAlarm(latest.autoWatch);
    }
  }
}

// 1. 监听定时闹钟触发
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    runAutoWatchOnce('alarm');
  }
});

// 2. 插件安装或浏览器重启时恢复定时任务
chrome.runtime.onInstalled.addListener(async () => {
  const { autoWatch } = await loadAllConfig();
  await scheduleNextAlarm(autoWatch);
});

chrome.runtime.onStartup.addListener(async () => {
  const { autoWatch } = await loadAllConfig();
  await scheduleNextAlarm(autoWatch);
});

// 3. 响应弹窗发来的配置保存与“立即巡检一次”指令
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || !msg.type) return false;

  if (msg.type === 'SAVE_AUTO_WATCH') {
    (async () => {
      const nextCfg = {
        ...DEFAULT_AUTO_WATCH,
        ...(msg.config || {}),
      };
      nextCfg.intervalMinutes = Math.max(10, Math.min(240, Number(nextCfg.intervalMinutes) || 20));
      nextCfg.urls = Array.isArray(nextCfg.urls)
        ? nextCfg.urls.map((u) => String(u || '').trim()).filter((u) => /^https?:\/\//i.test(u))
        : [];
      await chrome.storage.local.set({ autoWatchConfig: nextCfg });
      await scheduleNextAlarm(nextCfg);
      sendResponse({ ok: true, config: nextCfg });
    })();
    return true;
  }

  if (msg.type === 'RUN_AUTO_WATCH_NOW') {
    runAutoWatchOnce('manual').then((res) => sendResponse(res));
    return true;
  }

  return false;
});
