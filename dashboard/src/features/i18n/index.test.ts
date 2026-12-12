import { afterEach, expect, it, vi } from 'vitest';
import chinese from '../../../public/locales/zh-cn.json';
import persian from '../../../public/locales/fa.json';

afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
});

it('keeps statistics labels available across locale upgrades and incomplete translations', async () => {
    vi.stubEnv('VITE_LOCALE_REVISION', 'example');
    const fetchLocale = vi.fn(async (url: string) =>
        Response.json(url === '/locales/fa.json?v=example' ? persian :
            url === '/locales/zh-cn.json?v=example' ? chinese : {}),
    );
    vi.stubGlobal('fetch', fetchLocale);
    const { default: i18n } = await import('./index');

    expect(i18n.t('stats.all')).toBe('All admins');
    expect(fetchLocale).not.toHaveBeenCalled();
    await i18n.changeLanguage('fa');
    expect(i18n.t('stats.all')).toBe('همهٔ مدیران');
    expect(i18n.t('stats.range1')).toBe('۲۴ ساعت');
    expect(document.documentElement.dir).toBe('rtl');
    await i18n.changeLanguage('zh-CN');
    expect(i18n.t('name')).toBe(chinese.name);
    expect(document.documentElement.dir).toBe('ltr');
    await i18n.changeLanguage('ru');
    expect(i18n.t('stats.all')).toBe('All admins');
    expect([1, 7, 30, 90].map(days => i18n.t(`stats.range${days}`))).toEqual(['24h', '7d', '30d', '90d']);
});
