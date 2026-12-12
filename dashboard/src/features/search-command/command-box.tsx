import { useTranslation } from "react-i18next";
import { useState, useEffect } from "react";
import {
    CommandDialog,
    CommandEmpty,
    CommandInput,
    CommandList,
    ScrollArea,
} from "@marzneshin/common/components";
import { SearchBox } from "./search-box";
import { CommandItems } from "./command-items";

export function CommandBox() {
    const { t } = useTranslation();
    const [open, setOpen] = useState(false);

    useEffect(() => {
        const down = (e: KeyboardEvent) => {
            if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                setOpen((open) => !open);
            }
        };
        document.addEventListener("keydown", down);
        return () => document.removeEventListener("keydown", down);
    }, []);

    return (
        <>
            <SearchBox aria-expanded={open} onClick={() => setOpen(true)} />
            <CommandDialog title={t("search")} open={open} onOpenChange={setOpen}>
                <CommandInput
                    placeholder={t("search")}
                    className="focus:ring-0 ring-0 m-1 border-none"
                />
                <ScrollArea className="max-h-100">
                    <CommandList>
                        <CommandEmpty>{t("table.no-result-found")}</CommandEmpty>
                        <CommandItems setOpen={setOpen} />
                    </CommandList>
                </ScrollArea>
            </CommandDialog>
        </>
    );
}
