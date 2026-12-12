import { Fragment } from "react";
import {
    CommandGroup,
    CommandItem,
    CommandSeparator,
} from "@marzneshin/common/components";
import { useNavigate } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";
import { useAuth } from "@marzneshin/modules/auth";
import { commandGroups } from "./commands";

export function CommandItems({ setOpen }: { setOpen: (open: boolean) => void }) {
    const navigate = useNavigate();
    const { t } = useTranslation();
    const { isSudo } = useAuth();

    return commandGroups(isSudo()).map(({ group, items }, index) => (
        <Fragment key={group}>
            {index > 0 && <CommandSeparator />}
            <CommandGroup heading={t(group)}>
                {items.map(({ label, to, icon }) => (
                    <CommandItem
                        key={label}
                        className="gap-2 [&>svg]:size-4"
                        onSelect={() => {
                            navigate({ to });
                            setOpen(false);
                        }}
                    >
                        {icon}
                        <span>{t(label)}</span>
                    </CommandItem>
                ))}
            </CommandGroup>
        </Fragment>
    ));
}
