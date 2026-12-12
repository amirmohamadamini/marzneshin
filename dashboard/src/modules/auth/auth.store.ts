import { fetch, queryClient } from '@marzneshin/common/utils';
import type { AdminType } from '@marzneshin/modules/admins/types';
import { create } from 'zustand';
import { subscribeWithSelector } from 'zustand/middleware';

type CurrentAdmin = Pick<AdminType, 'username' | 'is_sudo'>;

type AdminStateType = {
    getCurrentAdmin: () => Promise<CurrentAdmin | null>;
    getAuthToken: () => string | null;
    isSudo: () => boolean;
    setAuthToken: (token: string) => void;
    removeAuthToken: () => void;
    setSudo: (isSudo: boolean) => void;
}

export const useAuth = create(
    subscribeWithSelector<AdminStateType>(() => ({
        getCurrentAdmin: async () => {
            try {
                return await fetch<CurrentAdmin>('/admins/current');
            } catch {
                return null;
            }
        },
        getAuthToken: () => {
            return localStorage.getItem('token');
        },
        isSudo: () => {
            const isSudo = localStorage.getItem('is-sudo')
            return isSudo === "true";
        },
        setSudo: (isSudo) => {
            localStorage.setItem('is-sudo', String(isSudo));
        },
        setAuthToken: (token: string) => {
            localStorage.setItem('token', token);
        },
        removeAuthToken: () => {
            localStorage.removeItem('token');
            localStorage.removeItem('is-sudo');
            queryClient.clear();
        },
    }))
)
