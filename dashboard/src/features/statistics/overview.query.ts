import { useQuery } from "@tanstack/react-query";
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
    admins: AdminStats[];
    traffic: number;
    series: { timestamp: number; traffic: number }[];
    users: { username: string; traffic: number }[];
    nodes: { id: number | null; name: string | null; traffic: number }[];
};

export function useOverview(days: number, adminId: number | undefined, sudo: boolean) {
    return useQuery({
        queryKey: ["system", "stats", "overview", sudo, days, adminId],
        queryFn: ({ signal }) =>
            fetch<Overview>("/system/stats/overview", {
                query: { days, admin_id: adminId },
                signal,
            }),
        gcTime: 0,
        retry: false,
    });
}
