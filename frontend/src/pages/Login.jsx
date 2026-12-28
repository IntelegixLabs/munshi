import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext.jsx';
import { errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';

export default function Login() {
  const t = useT();
  const navigate = useNavigate();
  const location = useLocation();
  const { isAuthenticated, login } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  if (isAuthenticated) return <Navigate to="/" replace />;

  async function onSubmit(event) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username.trim(), password);
      navigate(location.state?.from || '/', { replace: true });
    } catch (caught) {
      setError(caught);
      setSubmitting(false);
    }
  }

  // Wrong credentials come back as 401 and are shown as one message that does
  // not say whether the username exists.
  const errorKey = error ? (error.kind === 'unauthorized' ? 'login.invalid' : errorMessageKey(error)) : null;

  return (
    <div className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 px-5 pb-[calc(20rem+env(safe-area-inset-bottom))] pt-[calc(2rem+env(safe-area-inset-top))]">
      <div className="flex animate-rise flex-col items-center gap-3 text-center">
        <div
          aria-hidden="true"
          className="flex h-16 w-16 items-center justify-center rounded-2xl bg-blue-500 font-sans text-3xl font-bold text-white"
        >
          M
        </div>
        <h1 className="text-2xl font-bold tracking-tight">{t('app.name')}</h1>
        <p className="text-ink-600">{t('app.tagline')}</p>
      </div>
      <form
        onSubmit={onSubmit}
        className="flex animate-rise flex-col gap-4 [animation-delay:100ms]"
        noValidate
      >
        <h2 className="mt-10 text-xl font-bold">{t('login.title')}</h2>
        <label className="mt-6 flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('login.username')}
          <input
            className="field"
            type="text"
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('login.password')}
          <input
            className="field"
            type="password"
            name="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {errorKey ? (
          <p role="alert" className="font-medium text-coral-600">
            {t(errorKey)}
          </p>
        ) : null}
        <button type="submit" className="mt-4 btn-primary" disabled={submitting || !username.trim() || !password}>
          {submitting ? t('login.submitting') : t('login.submit')}
        </button>
        <p className="mt-6 text-center text-ink-700">
          {t('login.noAccount')}{' '}
          <Link to="/signup" className="font-semibold text-leaf-700 underline">
            {t('login.signupLink')}
          </Link>
        </p>
      </form>
    </div>
  );
}
