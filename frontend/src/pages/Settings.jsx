import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import LanguageSwitch from '../components/LanguageSwitch.jsx';
import { errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';

const MIN_PASSWORD_LENGTH = 8;
const MIN_USERNAME_LENGTH = 3;

// Maps a failed save to a translated message. The server's own text is never shown.
function saveErrorKey(error) {
  if (error?.status === 409) return 'settings.error.taken';
  if (error?.status === 400) return 'settings.error.wrongPassword';
  if (error?.status === 403) return 'settings.error.ownerOnly';
  if (error?.status === 422) return 'settings.error.invalid';
  return errorMessageKey(error);
}

// Edit the shop name, the username and the password. The shop name belongs to the shop, so
// only the owner can change it. The username and password need the current password.
function AccountForm({ user }) {
  const t = useT();
  const queryClient = useQueryClient();
  const isOwner = user.role === 'owner';
  const [shopName, setShopName] = useState(user.shop?.name ?? '');
  const [username, setUsername] = useState(user.username);
  const [password, setPassword] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');

  const shopChanged = isOwner && shopName.trim() !== (user.shop?.name ?? '');
  const usernameChanged = username.trim().toLowerCase() !== user.username;
  const passwordChanged = password.length > 0;
  const needsCurrent = usernameChanged || passwordChanged;
  const valid =
    (!isOwner || shopName.trim().length > 0) &&
    username.trim().length >= MIN_USERNAME_LENGTH &&
    (!passwordChanged || password.length >= MIN_PASSWORD_LENGTH) &&
    (!needsCurrent || currentPassword.length > 0);
  const canSave = (shopChanged || usernameChanged || passwordChanged) && valid;

  const save = useMutation({
    mutationFn: (body) => api('/auth/me', { method: 'PATCH', body }),
    onSuccess: (data) => {
      // The header and every other screen read the profile from this cache entry.
      queryClient.setQueryData(['me'], data);
      setShopName(data.shop?.name ?? '');
      setUsername(data.username);
      setPassword('');
      setCurrentPassword('');
    },
  });

  // Typing after a save or an error clears the message.
  const edit = (setter) => (event) => {
    if (!save.isIdle) save.reset();
    setter(event.target.value);
  };

  const onSubmit = (event) => {
    event.preventDefault();
    if (!canSave || save.isPending) return;
    const body = {};
    if (shopChanged) body.shop_name = shopName.trim();
    if (usernameChanged) body.username = username.trim();
    if (passwordChanged) body.password = password;
    if (needsCurrent) body.current_password = currentPassword;
    save.mutate(body);
  };

  return (
    <form onSubmit={onSubmit} className="mt-3 flex flex-col gap-4" noValidate>
      <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
        {t('settings.shopName')}
        <input
          className="field disabled:opacity-60"
          type="text"
          name="shop_name"
          autoComplete="organization"
          maxLength={200}
          disabled={!isOwner}
          value={shopName}
          onChange={edit(setShopName)}
        />
        {!isOwner ? <span className="text-xs font-normal text-ink-600">{t('settings.ownerOnly')}</span> : null}
      </label>

      <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
        {t('settings.username')}
        <input
          className="field"
          type="text"
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          maxLength={64}
          value={username}
          onChange={edit(setUsername)}
        />
        <span className="text-xs font-normal text-ink-600">{t('signup.usernameHint')}</span>
      </label>

      <label className="flex flex-col gap-1.5 text-xs font-semibold text-ink-800">
        {t('settings.newPassword')}
        <input
          className="field"
          type="password"
          name="new_password"
          autoComplete="new-password"
          minLength={MIN_PASSWORD_LENGTH}
          value={password}
          onChange={edit(setPassword)}
        />
        <span className="text-xs font-normal text-ink-600">{t('settings.newPasswordHint')}</span>
      </label>

      {needsCurrent ? (
        <label className="flex animate-rise flex-col gap-1.5 text-xs font-semibold text-ink-800">
          {t('settings.currentPassword')}
          <input
            className="field"
            type="password"
            name="current_password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={edit(setCurrentPassword)}
          />
          <span className="text-xs font-normal text-ink-600">{t('settings.currentPasswordHint')}</span>
        </label>
      ) : null}

      {save.isError ? (
        <p role="alert" className="animate-fade-in font-medium text-coral-600">
          {t(saveErrorKey(save.error))}
        </p>
      ) : null}
      {save.isSuccess ? (
        <p role="status" className="animate-fade-in font-medium text-leaf-700">
          {t('settings.saved')}
        </p>
      ) : null}

      <button type="submit" className="btn-primary" disabled={!canSave || save.isPending}>
        {save.isPending ? t('settings.saving') : t('settings.save')}
      </button>
    </form>
  );
}

export default function Settings() {
  const t = useT();
  const { me } = useAuth();
  const user = me.data;
  const roleKey = user?.role ? `role.${user.role}` : null;

  return (
    <section className="flex flex-col gap-6">
      <h1 className="text-xl font-bold tracking-tight">{t('settings.title')}</h1>

      <div>
        <h2 className="text-base font-semibold">{t('settings.language')}</h2>
        <p className="mb-3 text-gray-700">{t('settings.languageHelp')}</p>
        <LanguageSwitch />
      </div>

      <div>
        <h2 className="text-base font-semibold">{t('settings.account')}</h2>
        {roleKey ? (
          <p className="mt-1 text-ink-700">
            {t('settings.role')}: <span className="font-medium text-ink">{t(roleKey)}</span>
          </p>
        ) : null}
        {user ? <AccountForm user={user} /> : null}
      </div>
    </section>
  );
}
