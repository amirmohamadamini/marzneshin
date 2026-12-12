import * as React from "react"
import { type Column } from "@tanstack/react-table";
import { useEntityTableContext } from "../contexts";
import { useScreenBreakpoint } from "@marzneshin/common/hooks";
import { useTranslation } from "react-i18next";
import {
    Button,
    Drawer,
    Command,
    Popover,
    CommandEmpty,
    CommandGroup,
    CommandInput,
    CommandItem,
    CommandList,
    DrawerContent,
    DrawerTrigger,
    PopoverContent,
    PopoverTrigger,
} from "@marzneshin/common/components"
import { Filter, FilterX } from "lucide-react";

interface DataTableColumnHeaderFilterOptionProps<TData, TValue>
    extends React.HTMLAttributes<HTMLDivElement> {
    title: string
    options: string[]
    column: Column<TData, TValue>
}

export function DataTableColumnHeaderFilterOption<TData, TValue>(
    { title, column, options }: DataTableColumnHeaderFilterOptionProps<TData, TValue>
) {
    const [open, setOpen] = React.useState(false)
    const isDesktop = useScreenBreakpoint("md");
    const { filters, table } = useEntityTableContext();
    const { t } = useTranslation();
    const selectedOption = filters.columnsFilter[column.id];
    const trigger = (
        <Button type="button" variant="ghost" size="sm" className="data-[state=open]:bg-accent gap-2">
            {selectedOption || title}
            <Filter className="size-4" />
        </Button>
    );
    const menu = (
        <Command>
            <CommandInput className="border-0 focus:ring-0" placeholder={t("search")} />
            <CommandList>
                <CommandEmpty>{t("table.no-result-found")}</CommandEmpty>
                <CommandGroup>
                    {options.map(option => (
                        <CommandItem key={option} value={option} onSelect={() => applyFilter(option)}>
                            {option}
                        </CommandItem>
                    ))}
                </CommandGroup>
            </CommandList>
        </Command>
    );

    function applyFilter(value?: string) {
        table.setPageIndex(0);
        filters.setColumnsFilter({ ...filters.columnsFilter, [column.id]: value });
        setOpen(false);
    }

    return (
        <div className="flex items-center">
            {isDesktop ? (
                <Popover open={open} onOpenChange={setOpen}>
                    <PopoverTrigger asChild>{trigger}</PopoverTrigger>
                    <PopoverContent className="w-[200px] p-0" align="start">{menu}</PopoverContent>
                </Popover>
            ) : (
                <Drawer open={open} onOpenChange={setOpen}>
                    <DrawerTrigger asChild>{trigger}</DrawerTrigger>
                    <DrawerContent>
                        <div className="mt-4 border-t">{menu}</div>
                    </DrawerContent>
                </Drawer>
            )}
            {selectedOption && (
                <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="p-2 hover:text-destructive"
                    onClick={() => applyFilter()}
                    aria-label={t("table.clearFilter", { name: title })}
                >
                    <FilterX className="size-4" />
                </Button>
            )}
        </div>
    );
}
