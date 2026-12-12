import dayjs from 'dayjs';
import i18n from 'i18next';
import "dayjs/locale/fa";
import "dayjs/locale/ru";
import "dayjs/locale/zh-cn";
import "dayjs/locale/ar";
import LanguageDetector from 'i18next-browser-languagedetector';
import HttpApi from 'i18next-http-backend';
import { initReactI18next } from 'react-i18next';
import english from '../../../public/locales/en.json';

declare module 'i18next' {
    interface CustomTypeOptions {
        returnNull: false;
    }
}

i18n.on('languageChanged', (lng) => {
    dayjs.locale(lng);
    document.documentElement.lang = lng;
    document.documentElement.dir = i18n.dir(lng);
});

i18n
    .use(LanguageDetector)
    .use(HttpApi)
    .use(initReactI18next)
    .init({
        debug: process.env.NODE_ENV === 'development',
        fallbackLng: 'en',
        // Keep the fallback in sync with the UI, even before a locale request finishes.
        resources: { en: { translation: english } },
        partialBundledLanguages: true,
        interpolation: {
            escapeValue: false,
        },
        react: {
            useSuspense: false,
        },
        load: 'all',
        lowerCaseLng: true,
        detection: {
            order: ['localStorage', 'sessionStorage', 'cookie', 'navigator'],
        },
        backend: {
            loadPath: `/locales/{{lng}}.json?v=${import.meta.env.VITE_LOCALE_REVISION}`,
        },
        supportedLngs: ['en', 'kur', 'kmr', 'ckb', 'fa', 'ru', 'ar', 'zh-cn'],
    });

export default i18n;
