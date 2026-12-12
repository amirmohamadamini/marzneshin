import type { ColumnDef } from "@tanstack/react-table";
import {
    type AdminType,
    AdminEnabledPill,
    AdminPermissionPill,
} from "@marzneshin/modules/admins";
import {
    DataTableActionsCell,
    DataTableColumnHeader
} from "@marzneshin/libs/entity-table"
import i18n from "@marzneshin/features/i18n";
import { QuotaStatus, QuotaMeter } from "../../quota-summary";
import {
    NoPropogationButton,
} from "@marzneshin/common/components";
import {
    type ColumnActions
} from "@marzneshin/libs/entity-table";

export const columns = (actions: ColumnActions<AdminType>): ColumnDef<AdminType, any>[] => [
    {
        accessorKey: "username",
        header: ({ column }) => (
            <DataTableColumnHeader title={i18n.t("username")} column={column} />
        ),
    },
    {
        accessorKey: "enabled",
        enableSorting: false,
        header: ({ column }) => (
            <DataTableColumnHeader
                title={i18n.t("enabled")}
                column={column}
            />
        ),
        cell: ({ row }) => <AdminEnabledPill admin={row.original} />,
    },
    {
        accessorKey: "is_sudo",
        header: ({ column }) => (
            <DataTableColumnHeader
                title={i18n.t("page.admins.permission")}
                column={column}
            />
        ),
        cell: ({ row }) => <AdminPermissionPill admin={row.original} />,
    },
    {
        id: "quota",
        header: () => i18n.t("quota.title"),
        enableSorting: false,
        cell: ({ row: { original: admin } }) => admin.is_sudo || !admin.quota
            ? i18n.t("unlimited")
            : <QuotaStatus status={admin.quota.status} />,
    },
    ...(["users", "traffic"] as const).map((field): ColumnDef<AdminType> => ({
        id: field,
        header: () => i18n.t(field === "users" ? "users" : "stats.traffic"),
        enableSorting: false,
        cell: ({ row: { original: admin } }) => admin.is_sudo || !admin.quota
            ? "—"
            : <div className="min-w-28 whitespace-nowrap">
                <QuotaMeter quota={admin.quota} users={field === "users"} />
            </div>,
    })),
    {
        id: "expires_at",
        header: () => i18n.t("quota.expiry"),
        enableSorting: false,
        cell: ({ row: { original: admin } }) => (
            <bdi className="whitespace-nowrap">
                {(!admin.is_sudo && admin.quota?.expires_at?.slice(0, 10)) || i18n.t("never")}
            </bdi>
        ),
    },
    {
        id: "actions",
        cell: ({ row }) => (
            <NoPropogationButton>
                <DataTableActionsCell {...actions} row={row} />
            </NoPropogationButton>
        ),
    }
];
