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
import { useAuth } from "@marzneshin/modules/auth";
import { CommandItems } from "./command-items";
import { commandItems } from "./commands";

export function CommandBox() {
    const { t } = useTranslation();
    const [open, setOpen] = useState(false);
    const { isSudo } = useAuth();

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
                        <CommandItems items={commandItems} isSudo={isSudo} setOpen={setOpen} />
                    </CommandList>
                </ScrollArea>
            </CommandDialog>
        </>
    );
}


