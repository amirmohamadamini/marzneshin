import { useTranslation } from 'react-i18next';
import type { FC, ButtonHTMLAttributes } from "react";
import { SearchIcon } from "lucide-react";

export const SearchBox: FC<ButtonHTMLAttributes<HTMLButtonElement>> = ({ ...props }) => {
    const { t } = useTranslation();
    return (
        <button type="button" aria-haspopup="dialog" aria-keyshortcuts="Control+k Meta+k"
            className="bg-gray-800 p-2 md:w-60 flex flex-row items-center rounded-md justify-between"
            {...props}
        >
            <span className="flex flex-row items-center gap-1">
                <SearchIcon className="size-4 text-muted dark:text-muted-foreground" />
                <span className="text-sm text-muted dark:text-muted-foreground">{t("search")}</span>
            </span>
            <kbd aria-hidden="true" className="pointer-events-none md:inline-flex h-5 select-none items-center gap-1 rounded bg-gray-600 px-1.5 font-mono text-[10px] font-medium text-muted dark:text-muted-foreground hidden">
                <span className="text-xs">CTRL</span>K
            </kbd>
        </button>
    );
};
