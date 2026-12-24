# BidScout Chrome 接单剪藏助手（Manifest V3）

零构建步骤、开箱即用。当你在 Chrome 正常浏览 **Upwork / Freelancer / Reddit / 小红书 / 猿急送 / 电鸭社区 / GitHub** 的项目详情页时，点一下插件图标即可把当前页面一键发送到本地或线上 BidScout，自动 AI 拆解标题/预算/国家/技能、打分并生成完整英文提案（或社区破冰回复）与中文译文。

---

## 一、3 步安装到 Chrome

1. 打开 Chrome 浏览器，地址栏输入并访问：`chrome://extensions/`
2. 打开页面右上角的 **「开发者模式（Developer mode）」** 开关；
3. 点击左上角 **「加载已解压的扩展程序（Load unpacked）」**，选择本项目的 `extension/` 文件夹即可；
4. 建议点击 Chrome 地址栏右侧的拼图图标，将 **「BidScout 接单剪藏助手」** 固定（Pin）到工具栏，方便随时一键剪藏。

> **更新插件提示**：后续拉取最新代码修改了 `extension/` 目录文件后，请在 `chrome://extensions/` 页面点击本插件卡片右下角的 **刷新图标** 使其生效。

---

## 二、连接本地开发服务

1. 启动本地 BidScout Web 服务（默认监听 `http://127.0.0.1:18080`）：
   ```powershell
   python -m src.web
   ```
2. 点击 Chrome 工具栏上的 **BidScout 剪藏助手** 图标 → 点击右上角 **⚙️**；
3. **服务地址** 填入 `http://127.0.0.1:18080`（本地免登模式 API Key 留空即可），点击 **「保存设置」**。

---

## 三、连接线上服务器（推荐生产配置）

由于生产安全模式（`BIDSCOUT_ENV=production`）默认开启登录保护并关闭了浏览器扩展跨域，连接线上服务器需先完成以下两步：

### 1. 在线上服务器 `.env` 中开启 API Key 与扩展跨域

编辑服务器 `/opt/Bidscout/.env`，添加或确认以下两项：

```env
# 给 Chrome 剪藏插件使用的访问密钥（建议用 openssl rand -hex 24 生成）
BIDSCOUT_API_KEY=your-strong-random-token

# 允许 Chrome 扩展程序跨域请求线上 API
BIDSCOUT_ALLOW_EXTENSION_CORS=true
```

修改 `.env` 后重建 Web 容器生效（注意 `restart` 不会重新加载 `.env`）：

```bash
cd /opt/Bidscout
docker compose up -d --force-recreate bidscout-web
```

### 2. 在 Chrome 插件中填写线上地址与密钥

1. 点击 Chrome 工具栏上的 **BidScout 剪藏助手** 图标 → 点击弹窗右上角 **⚙️**；
2. **服务地址** 改为你的线上域名（如 `https://bid.yourdomain.com`，末尾不加 `/`）；
3. **API Key** 填入与服务器 `.env` 一致的 `BIDSCOUT_API_KEY`；
4. 点击 **「保存设置」**，插件会自动拉取线上 Skill 列表，拉取成功即代表已连通。

---

## 四、日常使用与常见问题

### 日常使用
- **手动单页/批量剪藏**：在 Chrome 打开任意外包项目详情页或猿急送/Upwork 列表页 → 点击工具栏 **BidScout 剪藏助手** → 点击 **「一键导入」** 或 **「批量导入已选项目」**（支持一键勾选「高分同步推群机器人」）。
- **后台定时自动巡检（免手动点击）**：
  1. 点击插件弹窗右上角 **⏰** 按钮打开巡检设置；
  2. 勾选 **「开启」**，设置巡检间隔（建议 `15–30` 分钟，自动附带 `0–3` 分钟随机抖动）；
  3. 填入需要巡检的列表页 URL（每行一个，如 `https://www.yuanjisong.com/job`、`https://www.upwork.com/nx/find-work/most-recent`）；
  4. 点击 **「保存巡检设置」**，之后只要 Chrome 保持打开，插件会定时在后台静默打开标签页（不抢焦点）提取新单、自动去重与 AI 精筛并推高分群消息，随后自动关闭临时标签页；如检测到人机验证/验证码，会自动暂停巡检并弹桌面通知提醒人工处理。

### 常见报错排查

| 现象 | 可能原因 | 解决方法 |
| :--- | :--- | :--- |
| 提示 `Failed to fetch` 或跨域被拦截 | 线上未开启扩展跨域，或服务地址填错 | 确认服务器 `.env` 已配置 `BIDSCOUT_ALLOW_EXTENSION_CORS=true` 并已 `--force-recreate` 重建 `bidscout-web` |
| 返回 `401 未登录或登录已过期` | 插件填的 API Key 与服务器 `.env` 不一致 | 核对插件设置中的 API Key 与服务器 `BIDSCOUT_API_KEY` 完全一致 |
| 提示 `504 Gateway Timeout` | Nginx 默认 `proxy_read_timeout` 过短 | 确认 Nginx 对 `/api/v1/jobs/import` 已设置 `proxy_read_timeout 120s` |
