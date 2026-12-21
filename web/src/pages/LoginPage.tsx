import React, { useState } from 'react';
import { KeyRound, Lock, Radar, ShieldCheck } from 'lucide-react';
import { bidscoutApi, type AuthStatusResponse } from '../api/client';

interface LoginPageProps {
  /** 服务端返回的认证配置（决定展示账号密码表单或纯 API Key 表单） */
  authStatus: AuthStatusResponse;
  /** 登录成功回调 */
  onLoginSuccess: (nextStatus: AuthStatusResponse) => void;
}

/**
 * BidScout 线上管理员登录页。
 *
 * 凭证直接提交给后端 /api/v1/auth/login，成功后由服务端签发 HttpOnly Cookie，
 * 前端不在 localStorage 或打包产物中保留任何长期密钥。
 */
export const LoginPage: React.FC<LoginPageProps> = ({ authStatus, onLoginSuccess }) => {
  const passwordMode = authStatus.password_login_enabled;
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setSubmitting(true);

    try {
      const result = passwordMode
        ? await bidscoutApi.login({ username: username.trim(), password })
        : await bidscoutApi.login({ api_key: apiKey.trim() });
      onLoginSuccess(result);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '登录失败，请检查凭证后重试');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-2xl bg-slate-900 border border-slate-800 shadow-2xl p-7 sm:p-8">
        {/* 顶部品牌标识 */}
        <div className="flex items-center gap-3 mb-6">
          <div className="w-11 h-11 rounded-xl bg-indigo-500 flex items-center justify-center shadow-lg shadow-indigo-500/20">
            <Radar className="w-6 h-6 text-white" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-white tracking-tight">BidScout 控制台</h1>
            <p className="text-xs text-slate-400">受安全会话保护 · 仅限授权管理员访问</p>
          </div>
        </div>

        {/* 登录表单 */}
        <form onSubmit={handleSubmit} className="space-y-4">
          {passwordMode ? (
            <>
              <div>
                <label
                  htmlFor="bidscout-username"
                  className="block text-xs font-medium text-slate-300 mb-1.5"
                >
                  管理员账号
                </label>
                <input
                  id="bidscout-username"
                  type="text"
                  autoComplete="username"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
                  placeholder="admin"
                />
              </div>

              <div>
                <label
                  htmlFor="bidscout-password"
                  className="block text-xs font-medium text-slate-300 mb-1.5"
                >
                  登录密码
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="bidscout-password"
                    type="password"
                    autoComplete="current-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-10 pr-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
                    placeholder="请输入管理员密码"
                  />
                </div>
              </div>
            </>
          ) : (
            <div>
              <label
                htmlFor="bidscout-apikey"
                className="block text-xs font-medium text-slate-300 mb-1.5"
              >
                访问密钥（API Key）
              </label>
              <div className="relative">
                <KeyRound className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="bidscout-apikey"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-10 pr-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
                  placeholder="请输入服务端配置的 BIDSCOUT_API_KEY"
                />
              </div>
            </div>
          )}

          {errorMsg && (
            <div className="rounded-lg bg-rose-500/10 border border-rose-500/30 px-3.5 py-2.5 text-xs text-rose-300">
              {errorMsg}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 text-white font-medium text-sm py-2.5 transition-colors cursor-pointer"
          >
            {submitting ? '正在验证身份...' : '登录控制台'}
          </button>
        </form>

        <div className="mt-6 pt-4 border-t border-slate-800/80 flex items-center gap-2 text-[11px] text-slate-400">
          <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0" />
          <span>采用 HttpOnly 签名会话与失败限流保护，连续错误 5 次将自动锁定 15 分钟。</span>
        </div>
      </div>
    </div>
  );
};
