import type { NodeType } from "@marzneshin/modules/nodes";
import { useMutation } from "@tanstack/react-query";
import { fetch, queryClient } from "@marzneshin/common/utils";
import { toast } from "sonner";
import i18n from "@marzneshin/features/i18n";
import { errorDetail } from "./error-detail";
import { NodesQueryFetchKey } from "./nodes.query";

export async function fetchAcceptCertificate(
    node: NodeType,
): Promise<NodeType> {
    // Only the certificate shown to the admin, not one that came later.
    return fetch<NodeType>(`/nodes/${node.id}/accept-certificate`, {
        method: "post",
        body: { fingerprint: node.refused_fingerprint },
    });
}

export const useAcceptCertificateMutation = () =>
    useMutation({
        mutationKey: [NodesQueryFetchKey, "accept-certificate"],
        mutationFn: fetchAcceptCertificate,
        onError: (error: Error, node) => {
            toast.error(i18n.t("events.update.error", { name: node.name }), {
                description: errorDetail(error),
            });
        },
        onSuccess: (node) => {
            toast.success(
                i18n.t("events.update.success.title", { name: node.name }),
            );
        },
        onSettled: () =>
            queryClient.invalidateQueries({ queryKey: [NodesQueryFetchKey] }),
    });
