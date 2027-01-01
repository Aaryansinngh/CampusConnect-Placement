import React, { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { MailCheck, KeyRound, ArrowRight, AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { authApi } from '../../api/auth';

export const VerifyEmailPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const tokenFromQuery = searchParams.get('token') || '';

  const [token, setToken] = useState(tokenFromQuery);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const autoSubmittedRef = useRef(false);

  const submitVerification = async (rawToken: string) => {
    const trimmed = rawToken.trim();
    if (trimmed.length < 16) {
      setError('Please provide a valid email verification token.');
      return;
    }

    setError(null);
    setLoading(true);
    try {
      const res = await authApi.verifyEmail(trimmed);
      setSuccessMessage(res.message);
    } catch (err: any) {
      setError(
        err.response?.data?.detail ||
          'Invalid or expired verification link. Please request a new verification email.'
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (tokenFromQuery && !autoSubmittedRef.current) {
      autoSubmittedRef.current = true;
      void submitVerification(tokenFromQuery);
    }
  }, [tokenFromQuery]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await submitVerification(token);
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-slate-800 to-indigo-950 flex flex-col justify-center items-center p-6">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center h-14 w-14 rounded-2xl bg-primary-600 text-white shadow-lg shadow-primary-600/30 mb-4">
            <MailCheck className="h-7 w-7" />
          </div>
          <h1 className="text-2xl font-extrabold text-white">Verify Your Email</h1>
          <p className="text-sm text-slate-400 mt-1">
            Confirm your email address to activate your CampusConnect account
          </p>
        </div>

        <div className="bg-white rounded-3xl shadow-2xl p-8 border border-slate-100">
          {loading && !successMessage && !error && (
            <div className="py-6 flex flex-col items-center gap-3 text-slate-600 text-sm">
              <Loader2 className="h-7 w-7 animate-spin text-primary-600" />
              <span>Verifying your email address...</span>
            </div>
          )}

          {error && (
            <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200 flex items-start gap-3 text-rose-700 text-sm">
              <AlertCircle className="h-5 w-5 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {successMessage ? (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 flex items-start gap-3 text-emerald-800 text-sm">
                <CheckCircle2 className="h-5 w-5 shrink-0 mt-0.5 text-emerald-600" />
                <span>{successMessage}</span>
              </div>
              <p className="text-xs text-slate-500">
                Students can now sign in on the CampusConnect Android app. Recruiters and TPO officers can sign in below.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                <Link
                  to="/recruiter/login"
                  className="py-2.5 px-4 bg-primary-600 hover:bg-primary-700 text-white font-semibold rounded-xl transition duration-150 flex items-center justify-center gap-1.5 text-sm"
                >
                  <span>Recruiter Login</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link
                  to="/admin/login"
                  className="py-2.5 px-4 bg-amber-600 hover:bg-amber-700 text-white font-semibold rounded-xl transition duration-150 flex items-center justify-center gap-1.5 text-sm"
                >
                  <span>TPO Admin Login</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>
          ) : (
            !loading && (
              <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-slate-700 mb-1.5">
                    Verification Token
                  </label>
                  <div className="relative">
                    <KeyRound className="h-5 w-5 text-slate-400 absolute left-3.5 top-3" />
                    <input
                      type="text"
                      required
                      value={token}
                      onChange={(e) => setToken(e.target.value)}
                      placeholder="Paste verification token"
                      className="w-full pl-11 pr-4 py-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary-500 focus:border-transparent text-sm"
                    />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full mt-2 py-3 px-4 bg-primary-600 hover:bg-primary-700 text-white font-semibold rounded-xl transition duration-150 flex items-center justify-center gap-2 shadow-lg shadow-primary-600/25 disabled:opacity-70"
                >
                  <span>Verify Email</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              </form>
            )
          )}

          <div className="mt-6 pt-5 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
            <Link to="/recruiter/login" className="hover:text-slate-900 font-medium">
              Recruiter Sign In
            </Link>
            <Link to="/admin/login" className="hover:text-slate-900 font-medium">
              TPO Admin Sign In
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
};
