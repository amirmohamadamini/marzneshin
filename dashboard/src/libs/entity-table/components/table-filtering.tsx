import { useState } from "react";
import { Input } from "@marzneshin/common/components";
import { useEntityTableContext } from "../contexts";
import { useTranslation } from "react-i18next";
import { useDebouncedCallback } from "use-debounce";

export function TableSearch() {
    const { primaryFilter, table } = useEntityTableContext();
    const [keyword, setKeyword] = useState(primaryFilter.columnFilters);
    const applySearch = useDebouncedCallback((value: string) => {
        if (value !== primaryFilter.columnFilters) {
            table.setPageIndex(0);
            primaryFilter.setColumnFilters(value);
        }
    }, 500);

    const { t } = useTranslation();
    const label = t("table.filter-placeholder", {
        name: t(primaryFilter.column, { defaultValue: primaryFilter.column }),
    });

    return (
        <Input
            aria-label={label}
            placeholder={label}
            value={keyword}
            onChange={(e) => {
                setKeyword(e.target.value);
                applySearch(e.target.value);
            }}
            className="w-full md:w-[20rem]"
        />
    );
}
