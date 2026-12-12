import { Moon, Sun } from "lucide-react";
import {
    DropdownMenuSub,
    DropdownMenuSubContent,
    DropdownMenuSubTrigger,
    DropdownMenuRadioGroup,
    DropdownMenuRadioItem,
    DropdownMenuPortal,
} from "@marzneshin/common/components";
import { useTheme, Theme } from "../theme-provider";
import { useTranslation } from "react-i18next";

export function ThemeToggle() {
    const { t } = useTranslation();
    const { theme, setTheme } = useTheme();

    return (
        <DropdownMenuSub>
            <DropdownMenuSubTrigger arrowDir="left" className="w-full flex">
                <div className="hstack gap-2  items-center justify-end w-full">
                    <span>{t('theme')}</span>
                    <div className="flex items-center">
                        <Sun className="w-4 h-4 m-0 transition-all transform scale-100 rotate-0 dark:scale-0 dark:-rotate-90" />
                        <Moon className="w-4 h-4 m-0 transition-all transform scale-0 rotate-90 dark:scale-100 dark:rotate-0" />
                    </div>
                </div>
            </DropdownMenuSubTrigger>
            <DropdownMenuPortal>
                <DropdownMenuSubContent className="space-y-1">
                    <DropdownMenuRadioGroup value={theme} onValueChange={(value) => setTheme(value as Theme)}>
                        {["system", "light", "dark"].map((value) => (
                            <DropdownMenuRadioItem key={value} value={value}>{t(value)}</DropdownMenuRadioItem>
                        ))}
                    </DropdownMenuRadioGroup>
                </DropdownMenuSubContent>
            </DropdownMenuPortal>
        </DropdownMenuSub>
    );

}
