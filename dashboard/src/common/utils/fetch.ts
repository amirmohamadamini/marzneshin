
import { FetchOptions, ofetch } from 'ofetch';
import i18n from 'i18next';
import { useAuth } from '@marzneshin/modules/auth';

export const $fetch = ofetch.create({
    baseURL: import.meta.env.VITE_BASE_API,
});

export const fetcher = <T = any>(
    url: string,
    ops: FetchOptions<'json'> = {}
) => {
    const token = useAuth.getState().getAuthToken();
    if (token) {
        ops['headers'] = {
            ...(ops?.headers || {}),
            Authorization: `Bearer ${token}`,
        };
    }
    return $fetch<T>(url, ops).catch((error) => {
        const code = error.data?.detail;
        if (typeof code === "string" && /^quota_[a-z_]+$/.test(code)) {
            error.message = i18n.t(`quota.errors.${code}`, { defaultValue: error.message });
        }
        throw error;
    });
};

export const fetch = fetcher;
