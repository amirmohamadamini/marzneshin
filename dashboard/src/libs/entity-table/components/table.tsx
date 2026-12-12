import {
    ColumnDef,
    flexRender,
} from "@tanstack/react-table";
import {
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
    Skeleton
} from "@marzneshin/common/components";
import { useTranslation } from "react-i18next";
import { useEntityTableContext } from "@marzneshin/libs/entity-table/contexts";
import { type FC, useEffect, useRef, useState } from "react";

interface DataTableProps<TData, TValue> {
    columns: ColumnDef<TData, TValue>[]
    onRowClick?: (object: TData) => void
}

// Only pin a leading identifier so selection checkboxes and actions stay reachable.
function identifierClass(id: string) {
    return ["username", "name", "remark", "tag"].includes(id)
        ? "max-md:first:sticky max-md:first:start-0 max-md:first:z-10 max-md:first:bg-background max-md:first:border-e max-md:max-w-[8rem] max-md:[overflow-wrap:anywhere]"
        : undefined;
}

const Headers = () => {
    const { table } = useEntityTableContext();
    return (
        table.getHeaderGroups().map(headerGroup => (
            <TableRow key={headerGroup.id}>
                {headerGroup.headers.map(header => (
                    <TableHead key={header.id} className={identifierClass(header.column.id)}>
                        {!header.isPlaceholder && flexRender(header.column.columnDef.header, header.getContext())}
                    </TableHead>
                ))}
            </TableRow>
        ))
    )
};

const Rows: FC<Readonly<DataTableProps<any, any>>> = ({
    columns,
    onRowClick
}) => {
    const { table } = useEntityTableContext();
    const { t } = useTranslation();

    return (table.getRowModel().rows?.length ? (
        table.getRowModel().rows.map(row => (
            <TableRow
                key={row.id}
                data-state={row.getIsSelected() ? "selected" : undefined}
                data-testid="entity-table-row"
                onClick={() => onRowClick?.(row.original)}
            >
                {row.getVisibleCells().map(cell => (
                    <TableCell key={cell.id} className={identifierClass(cell.column.id)}>
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                ))}
            </TableRow>
        ))
    ) : (
        <TableRow>
            <TableCell colSpan={columns.length} className="h-24 text-center">
                {t('table.no-result')}
            </TableCell>
        </TableRow>
    ))
};

const Loading = () => (
    <>
        {Array.from({ length: 5 }).map((_, rowIndex) => (
            <TableRow key={`skeleton-row-${rowIndex}`} className="w-full">
                <TableCell className="h-12">
                    <Skeleton className="w-full h-full" />
                </TableCell>
                <TableCell className="h-12">
                    <Skeleton className="w-full h-full" />
                </TableCell>
                <TableCell className="h-12">
                    <Skeleton className="w-full h-full" />
                </TableCell>
                <TableCell className="h-12">
                    <Skeleton className="w-full h-full" />
                </TableCell>
                <TableCell className="h-12">
                    <Skeleton className="w-full h-full" />
                </TableCell>
            </TableRow>
        ))}
    </>
);

export function EntityDataTable<TData, TValue>({
    columns,
    onRowClick,
}: Readonly<DataTableProps<TData, TValue>>) {
    const { isLoading } = useEntityTableContext();

    const { t } = useTranslation();
    const viewport = useRef<HTMLDivElement>(null);
    const [scrollable, setScrollable] = useState(false);

    useEffect(() => {
        const container = viewport.current;
        if (!container || !container.firstElementChild || typeof ResizeObserver === "undefined") return;
        const observer = new ResizeObserver(() => {
            setScrollable(container.scrollWidth > container.clientWidth);
        });
        observer.observe(container);
        observer.observe(container.firstElementChild);
        return () => observer.disconnect();
    }, []);

    return (
        <div className="min-w-0">
            {scrollable && (
                <p className="px-3 py-2 text-xs text-muted-foreground">{t("table.scroll")}</p>
            )}
            <div
                ref={viewport}
                className="relative w-full overflow-auto focus-visible:ring-inset focus-visible:ring-2"
                tabIndex={scrollable ? 0 : undefined}
                role={scrollable ? "region" : undefined}
                aria-label={scrollable ? t("table.scroll") : undefined}
            >
                <table className="w-full caption-bottom text-sm max-md:[&_td]:px-2 max-md:[&_th]:px-2 [&_th]:text-start">
                    <TableHeader><Headers /></TableHeader>
                    <TableBody>
                        {isLoading ? <Loading /> : <Rows onRowClick={onRowClick} columns={columns} />}
                    </TableBody>
                </table>
            </div>
        </div>
    );
}
