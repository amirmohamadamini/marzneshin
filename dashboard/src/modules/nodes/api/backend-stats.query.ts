import type { NodeType } from "@marzneshin/modules/nodes";
import { useQuery } from "@tanstack/react-query";
import { fetch } from "@marzneshin/common/utils";

type NodeBackendStatsQueryKey = [string, number, string, string];

export function backendPollInterval(failed: boolean) {
    return failed ? 30_000 : 5_000;
}

export async function fetchNodeBackendStats({
    queryKey,
    signal,
}: { queryKey: NodeBackendStatsQueryKey; signal: AbortSignal }) {
    return fetch<{ running: boolean }>(
        `/nodes/${queryKey[1]}/${queryKey[2]}/stats`,
        { signal, retry: 0 },
    );
}

export const useBackendStatsQuery = (node: NodeType, backend: string) => {
    const queryKey: NodeBackendStatsQueryKey = [
        "nodes",
        node.id,
        backend,
        "stats",
    ];

    return useQuery({
        queryKey,
        queryFn: fetchNodeBackendStats,
        retry: false,
        refetchInterval: (query) => backendPollInterval(query.state.status === "error"),
    });
};
