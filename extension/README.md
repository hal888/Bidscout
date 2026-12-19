# BidScout Chrome 接单剪藏助手（Manifest V3）

零构建步骤、开箱即用。当你在 Chrome 正常浏览 **Upwork / 猿急送 / Freelancer / 电鸭社区** 的项目详情页时，点一下插件图标即可把当前页面一键发送到本地 BidScout，自动 AI 拆解标题/预算/国家/技能、打分并生成完整英文提案与中文译文。

## 3 步安装到 Chrome
1. 打开 Chrome 地址栏输入 `chrome://extensions/`；
2. 打开右上角 **「开发者模式（Developer mode）」**；
3. 点击 **「加载已解压的扩展程序（Load unpacked）」**，选择本项目的 `extension/` 文件夹即可。

## 使用方法（本地模式）
1. 确保本地已启动 BidScout Web 服务（`python -m src.web`，默认 `http://127.0.0.1:8080`）；
2. 在 Chrome 打开任意外包项目详情页，点击右上角 **BidScout 剪藏助手** 图标；
3. 选择想用的竞标 Skill，点击 **「⚡ 一键导入并生成提案」**，完成后可直接在弹窗内 **「📋 一键复制」** 英文提案并核对中文译文，同时项目已自动入库进入接单工作台与投标跟进看板。

## 线上服务器部署与接入指南
当你把 BidScout 部署到云服务器后，无需修改插件代码即可继续使用：

1. **开启服务端 API 鉴权**：在线上服务器 `.env` 中设置强随机密钥并重启 Web 服务：
   ```dotenv
   BIDSCOUT_API_KEY=your-strong-random-token
   ```
   > 后端 [src/api/app.py](../src/api/app.py) 已内置放行 `chrome-extension://` 跨域，无需额外配置 CORS。
2. **配置 HTTPS（强烈推荐）**：通过 Nginx + Let's Encrypt 或 Cloudflare Tunnel 为 `http://127.0.0.1:8080` 提供 `https://` 域名访问，保护 API Key 与个人履历传输安全。
3. **在插件中填入线上地址与密钥**：
   - 点击浏览器右上角插件图标 → 点击弹窗右上角 **⚙️**；
   - **BidScout 本地服务地址** 改为线上域名（如 `https://bidscout.your-domain.com`，末尾不加斜杠）；
   - **API Key** 填入与服务器 `.env` 一致的 `BIDSCOUT_API_KEY`；
   - 点击 **「保存设置」**，插件会自动重新拉取线上 Skill 列表并立即生效。
4. **更新插件后刷新**：若之前已加载过本插件，修改 `manifest.json` 后请在 `chrome://extensions/` 点击插件卡片上的 **刷新图标** 使其生效。

