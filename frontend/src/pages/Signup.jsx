import { useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext.jsx';
import { errorMessageKey } from '../components/StateViews.jsx';
import { useI18n } from '../i18n/index.jsx';

const MIN_PASSWORD_LENGTH = 8;

export default function Signup() {
  const { t, language } = useI18n();
  const navigate = useNavigate();
  const { isAuthenticated, signup } = useAuth();
  const [shopName, setShopName] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [gstin, setGstin] = useState('');
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  if (isAuthenticated) return <Navigate to="/" replace />;

  const canSubmit =
    !submitting && shopName.trim() && username.trim() && password.length >= MIN_PASSWORD_LENGTH;

  async function onSubmit(event) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await signup({
        shop_name: shopName.trim(),
        username: username.trim().toLowerCase(),
        password,
        gstin: gstin.trim() ? gstin.trim().toUpperCase() : null,
        language,
      });
      navigate('/', { replace: true });
    } catch (caught) {
      setError(caught);
      setSubmitting(false);
    }
  }

  let errorKey = null;
  if (error) {
    if (error.status === 409) errorKey = 'signup.taken';
    else if (error.status === 422) errorKey = 'signup.invalid';
    else errorKey = errorMessageKey(error);
  }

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
        <h2 className="mt-10 text-xl font-bold">{t('signup.title')}</h2>
        <label className="mt-6 flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('signup.shopName')}
          <input
            className="field"
            type="text"
            name="shop_name"
            autoComplete="organization"
            maxLength={200}
            required
            value={shopName}
            onChange={(event) => setShopName(event.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('signup.username')}
          <input
            className="field"
            type="text"
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            maxLength={64}
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
          <span className="text-xs font-normal text-ink-600">{t('signup.usernameHint')}</span>
        </label>
        <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('signup.password')}
          <input
            className="field"
            type="password"
            name="password"
            autoComplete="new-password"
            minLength={MIN_PASSWORD_LENGTH}
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <span className="text-xs font-normal text-ink-600">{t('signup.passwordHint')}</span>
        </label>
        <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('signup.gstin')}
          <input
            className="field"
            type="text"
            name="gstin"
            autoCapitalize="characters"
            maxLength={15}
            value={gstin}
            onChange={(event) => setGstin(event.target.value)}
          />
        </label>
        {errorKey ? (
          <p role="alert" className="font-medium text-coral-600">
            {t(errorKey)}
          </p>
        ) : null}
        <p className="mt-4 text-center text-xs text-ink-600">{t('signup.terms')}</p>
        <button type="submit" className="btn-primary" disabled={!canSubmit}>
          {submitting ? t('signup.submitting') : t('signup.submit')}
        </button>
        <p className="mt-6 text-center text-ink-700">
          {t('signup.haveAccount')}{' '}
          <Link to="/login" className="font-semibold text-leaf-700 underline">
            {t('signup.loginLink')}
          </Link>
        </p>
      </form>
    </div>
  );
}
