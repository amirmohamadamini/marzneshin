import { NodeType } from "@marzneshin/modules/nodes";
import { useMutation } from "@tanstack/react-query";
import { fetch, queryClient } from "@marzneshin/common/utils";
import { toast } from "sonner";
import i18n from "@marzneshin/features/i18n";
import { errorDetail } from "./error-detail";
import { NodesQueryFetchKey } from "./nodes.query";

type UpdatedNode = NodeType & { message?: string | null };

export async function fetchUpdateNode(node: NodeType): Promise<UpdatedNode> {
    return fetch(`/nodes/${node.id}`, { method: 'put', body: node }).then((node) => {
        return node;
    });
}

const handleError = (error: Error, value: NodeType) => {
    toast.error(
        i18n.t('events.update.error', { name: value.name }),
        {
            description: errorDetail(error)
        })
}

const handleSuccess = (value: UpdatedNode) => {
    toast.success(
        i18n.t('events.update.success.title', { name: value.name }),
        {
            description: i18n.t('events.update.success.desc')
        })
    if (value.message)
        toast.warning(value.name, { description: value.message, duration: 20000 })
    queryClient.invalidateQueries({ queryKey: [NodesQueryFetchKey] })
}


const NodesUpdateFetchKey = "nodes";

export const useNodesUpdateMutation = () => {
    return useMutation({
        mutationKey: [NodesUpdateFetchKey],
        mutationFn: fetchUpdateNode,
        onError: handleError,
        onSuccess: handleSuccess,
    })
}
