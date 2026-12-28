import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, setUnauthorizedHandler } from '../api/client.js';
import { clearToken, getToken, setToken as storeToken } from '../lib/session.js';
import { useI18n } from '../i18n/index.jsx';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const queryClient = useQueryClient();
  const { setLanguage } = useI18n();
  const [token, setTokenState] = useState(getToken);

  const logout = useCallback(() => {
    clearToken();
    setTokenState(null);
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  const login = useCallback(async (username, password) => {
    const data = await api('/auth/login', {
      method: 'POST',
      body: { username, password },
      auth: false,
    });
    storeToken(data.access_token);
    setTokenState(data.access_token);
  }, []);

  // Creates the shop and owner account, and signs the new owner in.
  const signup = useCallback(async (fields) => {
    const data = await api('/auth/signup', {
      method: 'POST',
      body: fields,
      auth: false,
    });
    storeToken(data.access_token);
    setTokenState(data.access_token);
  }, []);

  const me = useQuery({
    queryKey: ['me'],
    queryFn: () => api('/auth/me'),
    enabled: Boolean(token),
  });

  // The user's stored language wins once the profile loads.
  const storedLanguage = me.data?.language;
  useEffect(() => {
    if (storedLanguage) setLanguage(storedLanguage);
  }, [storedLanguage, setLanguage]);

  const value = useMemo(
    () => ({ token, isAuthenticated: Boolean(token), me, login, signup, logout }),
    [token, me, login, signup, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}
