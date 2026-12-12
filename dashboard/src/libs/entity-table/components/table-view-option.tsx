import { DropdownMenuTrigger } from "@radix-ui/react-dropdown-menu"
import { MixerHorizontalIcon } from "@radix-ui/react-icons"
import { Table } from "@tanstack/react-table"

import {
    Button,
    DropdownMenu,
    DropdownMenuCheckboxItem,
    DropdownMenuContent,
    DropdownMenuLabel,
    DropdownMenuSeparator,
} from "@marzneshin/common/components"
import { useTranslation } from "react-i18next"

const columnLabels: Record<string, string> = {
    is_sudo: "sudo",
    owner_username: "owner",
    expire: "page.users.expire_date",
    expire_date: "page.users.expire_date",
    expire_strategy: "page.users.expire_method",
    used_traffic: "page.users.used_traffic",
    usage_coefficient: "page.nodes.usage_coefficient",
};

interface DataTableViewOptionsProps<TData> {
    table: Table<TData>
}

export function DataTableViewOptions<TData>({
    table,
}: DataTableViewOptionsProps<TData>) {
    const { t } = useTranslation();
    return (
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <Button
                    variant="outline"
                    className="ms-auto me-2 lg:flex"
                >
                    <MixerHorizontalIcon className="me-2 w-4 h-4" />
                    {t('view')}
                </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-[150px]">
                <DropdownMenuLabel>{t('table.toggle-column')}</DropdownMenuLabel>
                <DropdownMenuSeparator />
                {table
                    .getAllColumns()
                    .filter(
                        (column) =>
                            typeof column.accessorFn !== "undefined" && column.getCanHide()
                    )
                    .map((column) => {
                        return (
                            <DropdownMenuCheckboxItem
                                key={column.id}
                                className="capitalize"
                                checked={column.getIsVisible()}
                                onCheckedChange={(value) => column.toggleVisibility(!!value)}
                            >
                                {t(columnLabels[column.id] ?? column.id, {
                                    defaultValue: column.id.replace(/_/g, " "),
                                })}
                            </DropdownMenuCheckboxItem>
                        )
                    })}
            </DropdownMenuContent>
        </DropdownMenu>
    )
}
