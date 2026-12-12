import type { AdminQuota } from "@marzneshin/modules/admins/types";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetch } from "@marzneshin/common/utils";

export type AdminStats = {
    id: number | null;
    username: string | null;
    total: number;
    active: number;
    online: number;
    expired: number;
    limited: number;
    traffic: number;
};

export type Overview = {
    quota?: AdminQuota | null;
    admins: AdminStats[];
    traffic: number;
    series: { timestamp: number; traffic: number }[];
    users: { username: string; traffic: number }[];
    nodes: { id: number | null; name: string | null; traffic: number }[];
};

export function useOverview(username: string, sudo: boolean, days: number, adminId?: number) {
    return useQuery({
        queryKey: ["system", "stats", "overview", username, sudo, days, adminId],
        queryFn: ({ signal }) =>
            fetch<Overview>("/system/stats/overview", {
                query: { days, admin_id: adminId },
                signal,
            }),
        staleTime: 15_000,
        gcTime: 60_000,
        placeholderData: keepPreviousData,
        retry: false,
    });
}
