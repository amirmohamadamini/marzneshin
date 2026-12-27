
import { NodeType, NodesQueryFetchKey } from "@marzneshin/modules/nodes";
import { useMutation } from "@tanstack/react-query";
import { fetch, queryClient } from "@marzneshin/common/utils";
import { toast } from "sonner";
import i18n from "@marzneshin/features/i18n";

type DeletedNode = { message?: string | null };

export async function fetchDeleteNode(node: NodeType): Promise<DeletedNode> {
    return fetch<DeletedNode>(`/nodes/${node.id}`, { method: 'delete' });
}

const NodesDeleteFetchKey = "nodes";


const handleError = (error: Error, value: NodeType) => {
    toast.error(
        i18n.t('events.delete.error', { name: value.name }),
        {
            description: error.message
        })
}

const handleSuccess = (result: DeletedNode, value: NodeType) => {
    toast.success(
        i18n.t('events.delete.success.title', { name: value.name }),
        {
            description: i18n.t('events.delete.success.desc')
        })
    // The node is gone here, but its server may still accept the users.
    if (result.message)
        toast.warning(value.name, { description: result.message, duration: 20000 })
    queryClient.invalidateQueries({ queryKey: [NodesQueryFetchKey] })
}

export const useNodesDeletionMutation = () => {
    return useMutation({
        mutationKey: [NodesDeleteFetchKey],
        mutationFn: fetchDeleteNode,
        onError: handleError,
        onSuccess: handleSuccess,
    })
}
