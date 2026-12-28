import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from './client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { useI18n } from '../i18n/index.jsx';

// Switches the visible language at once (no reload) and, when signed in,
// stores it on the server with PATCH /api/v1/auth/me/language (Requirement 25.5).
export function useLanguageSwitch() {
  const { language, setLanguage } = useI18n();
  const { isAuthenticated } = useAuth();
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: (next) => api('/auth/me/language', { method: 'PATCH', body: { language: next } }),
    onSuccess: (_data, next) => {
      queryClient.setQueryData(['me'], (old) => (old ? { ...old, language: next } : old));
    },
  });

  const change = (next) => {
    setLanguage(next);
    if (isAuthenticated) mutation.mutate(next);
  };

  const retry = () => {
    if (mutation.variables) mutation.mutate(mutation.variables);
  };

  return { language, change, retry, mutation };
}
