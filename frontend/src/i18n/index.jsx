import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import en from './en.json';
import hi from './hi.json';
import { APP_NAME } from '../config.js';
import { LANGUAGES, getStoredLanguage, setStoredLanguage } from '../lib/session.js';

// The English product name comes from VITE_APP_NAME. The Hindi name stays a translation.
export const dictionaries = { en: { ...en, 'app.name': APP_NAME }, hi };

// Looks a key up in the chosen language, then in English, then returns the key.
// {name}-style placeholders are filled from vars.
export function translate(language, key, vars) {
  const text = dictionaries[language]?.[key] ?? dictionaries.en[key] ?? key;
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) =>
    vars[name] === undefined || vars[name] === null ? match : String(vars[name]),
  );
}

const I18nContext = createContext(null);

export function I18nProvider({ children }) {
  const [language, setLanguageState] = useState(getStoredLanguage);

  const setLanguage = useCallback((next) => {
    if (!LANGUAGES.includes(next)) return;
    setStoredLanguage(next);
    setLanguageState(next);
  }, []);

  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  const value = useMemo(
    () => ({
      language,
      setLanguage,
      t: (key, vars) => translate(language, key, vars),
    }),
    [language, setLanguage],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const context = useContext(I18nContext);
  if (!context) throw new Error('useI18n must be used inside I18nProvider');
  return context;
}

export function useT() {
  return useI18n().t;
}
