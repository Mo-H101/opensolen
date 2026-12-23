import React, { useState } from 'react';
import { Eye, EyeOff, Loader2, Lock, ShieldCheck } from 'lucide-react';
import { AuthApiError, loginWithToken } from '../api/opensolen';
import { BRAND } from '../config/brand';
import { OpenSolenLogo } from './OpenSolenLogo';

export interface AuthLockScreenProps {
  isDark: boolean;
  onUnlocked: () => void;
}

export const AuthLockScreen: React.FC<AuthLockScreenProps> = ({
  isDark,
  onUnlocked,
}) => {
  const [token, setToken] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = token.trim();
    if (!trimmed || submitting) return;

    setSubmitting(true);
    setError(null);
    try {
      await loginWithToken(trimmed);
      setToken('');
      onUnlocked();
    } catch (err) {
      if (err instanceof AuthApiError) {
        if (err.status === 429) {
          setError(
            err.retryAfter
              ? `Too many failed attempts. Try again in ${err.retryAfter}s.`
              : err.message
          );
        } else {
          setError(err.message || 'Invalid passphrase or PIN.');
        }
      } else {
        setError(
          err instanceof Error ? err.message : 'Could not verify passphrase.'
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className={`min-h-dvh w-full flex items-center justify-center p-4 sm:p-6 pt-safe pb-safe relative overflow-hidden font-sans transition-colors duration-300 ${
        isDark ? 'bg-[#09090B] text-zinc-100' : 'bg-[#FAF9F7] text-slate-900'
      }`}
    >
      {isDark && (
        <div className="pointer-events-none absolute top-0 start-1/2 -translate-x-1/2 rtl:translate-x-1/2 w-[640px] h-[340px] bg-[radial-gradient(ellipse_at_top,rgba(99,102,241,0.16),rgba(56,189,248,0.06)_45%,transparent_75%)]" />
      )}

      <div
        className={`relative z-10 w-full max-w-sm rounded-3xl border p-6 sm:p-7 space-y-6 opensolen-scale-in ${
          isDark
            ? 'bg-[#121216]/90 border-white/[0.1] shadow-[0_24px_64px_rgba(0,0,0,0.6),inset_0_1px_0_rgba(255,255,255,0.06)]'
            : 'bg-white border-slate-200/90 shadow-xl'
        }`}
      >
        <div className="flex flex-col items-center text-center space-y-3">
          <div className="relative">
            <div className="absolute -inset-2.5 rounded-2xl bg-gradient-to-tr from-sky-500/25 via-indigo-500/25 to-purple-500/25 blur-xl opacity-80" />
            <div
              className={`relative p-3 rounded-2xl border ${
                isDark
                  ? 'bg-[#16161C] border-white/[0.1]'
                  : 'bg-slate-50 border-slate-200'
              }`}
            >
              <OpenSolenLogo size={42} variant="color" idPrefix="auth-lock" />
            </div>
          </div>

          <div>
            <h1 className="text-xl font-semibold tracking-tight">Unlock {BRAND.display_name}</h1>
            <p
              className={`text-xs mt-1 ${
                isDark ? 'text-zinc-400' : 'text-slate-500'
              }`}
            >
              Enter your access passphrase or PIN to continue.
            </p>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <div className="space-y-1.5">
            <label
              htmlFor="opensolen-access-token"
              className={`block text-[11px] font-medium uppercase tracking-wider ${
                isDark ? 'text-zinc-400' : 'text-slate-500'
              }`}
            >
              Passphrase / PIN
            </label>
            <div
              className={`flex items-center gap-2 px-3.5 py-2.5 rounded-xl border transition-colors ${
                error
                  ? 'border-rose-500/60 focus-within:border-rose-400'
                  : isDark
                  ? 'bg-white/[0.03] border-white/[0.1] focus-within:border-indigo-400/70'
                  : 'bg-slate-50 border-slate-200 focus-within:border-indigo-400'
              }`}
            >
              <Lock
                className={`w-4 h-4 shrink-0 ${
                  isDark ? 'text-zinc-500' : 'text-slate-400'
                }`}
              />
              <input
                id="opensolen-access-token"
                type={showToken ? 'text' : 'password'}
                value={token}
                onChange={(e) => {
                  setToken(e.target.value);
                  if (error) setError(null);
                }}
                autoComplete="current-password"
                placeholder="Enter passphrase or PIN"
                className={`w-full bg-transparent outline-none text-base sm:text-sm ${
                  isDark
                    ? 'text-zinc-100 placeholder:text-zinc-500'
                    : 'text-slate-900 placeholder:text-slate-400'
                }`}
                disabled={submitting}
              />
              <button
                type="button"
                onClick={() => setShowToken((prev) => !prev)}
                className={`p-1 rounded-lg transition-colors shrink-0 ${
                  isDark
                    ? 'text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.06]'
                    : 'text-slate-400 hover:text-slate-700 hover:bg-slate-200/70'
                }`}
                aria-label={showToken ? 'Hide passphrase' : 'Show passphrase'}
              >
                {showToken ? (
                  <EyeOff className="w-4 h-4" />
                ) : (
                  <Eye className="w-4 h-4" />
                )}
              </button>
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className={`px-3 py-2 rounded-xl border text-xs ${
                isDark
                  ? 'bg-rose-500/10 border-rose-500/30 text-rose-300'
                  : 'bg-rose-50 border-rose-200 text-rose-700'
              }`}
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting || !token.trim()}
            className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl text-sm font-medium bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500 text-white shadow-[0_6px_20px_rgba(99,102,241,0.35)] hover:brightness-110 active:scale-[0.99] transition-all disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {submitting ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Unlocking...</span>
              </>
            ) : (
              <span>Unlock</span>
            )}
          </button>
        </form>

        <div
          className={`flex items-center justify-center gap-1.5 text-[11px] ${
            isDark ? 'text-zinc-500' : 'text-slate-400'
          }`}
        >
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
          <span>Protected by signed HttpOnly session cookies</span>
        </div>
      </div>
    </div>
  );
};
