import type { NodeType } from "@marzneshin/modules/nodes";
import { useQuery } from "@tanstack/react-query";
import { fetch } from "@marzneshin/common/utils";

export function backendPollInterval(failed: boolean) {
    return failed ? 30_000 : 5_000;
}

export function fetchNodeBackendStats(id: number, backend: string, signal: AbortSignal) {
    return fetch<{ running: boolean }>(`/nodes/${id}/${backend}/stats`, {
        signal,
        retry: 0,
    });
}

export const useBackendStatsQuery = (node: NodeType, backend: string) =>
    useQuery({
        queryKey: ["nodes", node.id, backend, "stats"],
        queryFn: ({ signal }) => fetchNodeBackendStats(node.id, backend, signal),
        retry: false,
        refetchInterval: (query) => backendPollInterval(query.state.status === "error"),
    });
