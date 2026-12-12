import { useQuery } from "@tanstack/react-query";
import { fetch } from "@marzneshin/common/utils";
import type { AdminQuota } from "@marzneshin/modules/admins/types";

export interface UsersStatsResponse {
    total: number;
    active: number;
    on_hold: number;
    expired: number;
    limited: number;
    online: number;
    quota: AdminQuota | null;
}

export const useUsersStatsQuery = (username: string, isSudo: boolean) =>
    useQuery({
        queryKey: ["system", "stats", "users", username, isSudo],
        queryFn: ({ signal }) => fetch<UsersStatsResponse>("/system/stats/users", { signal }),
        refetchInterval: isSudo ? false : 30_000,
        initialData: {
            total: 0, active: 0, on_hold: 0, expired: 0, limited: 0, online: 0, quota: null,
        },
    });
