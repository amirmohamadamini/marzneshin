import {
    ChevronLeftIcon,
    ChevronRightIcon,
    DoubleArrowLeftIcon,
    DoubleArrowRightIcon,
} from "@radix-ui/react-icons";
import {
    Button,
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@marzneshin/common/components";
import { useId } from "react";
import { useTranslation } from "react-i18next";
import { Table } from "@tanstack/react-table";
import { useLocalStorage } from "@uidotdev/usehooks";
import { useEntityTableContext } from "../contexts";

export function DataTablePagination<TData>({ table }: { table: Table<TData> }) {
    const { t, i18n } = useTranslation();
    const { entityKey, isLoading } = useEntityTableContext();
    const [, setRowsPerPage] = useLocalStorage<number>(`marzneshin-table-row-per-page-${entityKey}`, 10);
    const selectId = useId();
    const { pageSize, pageIndex } = table.getState().pagination;
    const total = table.getPageCount();
    const buttons = [
        { key: "first", icon: DoubleArrowLeftIcon, move: () => table.setPageIndex(0), enabled: table.getCanPreviousPage(), edge: true },
        { key: "previous", icon: ChevronLeftIcon, move: table.previousPage, enabled: table.getCanPreviousPage() },
        { key: "next", icon: ChevronRightIcon, move: table.nextPage, enabled: table.getCanNextPage() },
        { key: "last", icon: DoubleArrowRightIcon, move: () => table.setPageIndex(total - 1), enabled: table.getCanNextPage(), edge: true },
    ];

    return (
        <div className="flex flex-wrap justify-between items-center gap-2 p-2 text-sm font-medium">
            {table.options.onRowSelectionChange && (
                <div className="text-muted-foreground">
                    {table.getFilteredSelectedRowModel().rows.length} /{" "}
                    {table.getFilteredRowModel().rows.length} {t("table.selected")}
                </div>
            )}
            <div className="flex items-center gap-2">
                <label htmlFor={selectId}>{t("table.row-per-page")}</label>
                <Select
                    value={String(pageSize)}
                    onValueChange={(value) => {
                        const size = Number(value);
                        table.setPagination({ pageSize: size, pageIndex: 0 });
                        setRowsPerPage(size);
                    }}
                >
                    <SelectTrigger id={selectId} className="h-9 w-[76px]">
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent side="top">
                        {[10, 20, 50, 100].map(size => (
                            <SelectItem key={size} value={String(size)}>{size}</SelectItem>
                        ))}
                    </SelectContent>
                </Select>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 w-full md:w-auto">
                <span aria-live="polite">
                    {!isLoading && total > 0 && t("table.page", {
                        current: (pageIndex + 1).toLocaleString(i18n.language),
                        total: total.toLocaleString(i18n.language),
                    })}
                </span>
                <div className="flex items-center gap-1">
                    {buttons.map(({ key, icon: Icon, move, enabled, edge }) => (
                        <Button
                            key={key}
                            type="button"
                            variant="outline"
                            className={`p-0 size-9 ${edge ? "hidden lg:flex" : ""}`}
                            onClick={move}
                            disabled={isLoading || !enabled}
                            aria-label={t(`table.${key}`)}
                        >
                            <Icon className="size-4 rtl:rotate-180" />
                        </Button>
                    ))}
                </div>
            </div>
        </div>
    );
}
