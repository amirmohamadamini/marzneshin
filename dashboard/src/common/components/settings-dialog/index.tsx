import { type FC, type PropsWithChildren, useEffect } from "react";
import {
    ScrollArea,
    Sheet,
    SheetContent,
    SheetHeader,
    SheetDescription,
    SheetTitle,
} from "@marzneshin/common/components";
import { useTranslation } from "react-i18next";

export interface SettingsDialogProps {
    onOpenChange: (state: boolean) => void;
    open: boolean;
    onClose?: () => void;
}

export const SettingsDialog: FC<SettingsDialogProps & PropsWithChildren<{ description?: string | null }>> = ({
    open,
    onOpenChange,
    children,
    description,
    onClose = () => null,
}) => {
    const { t, i18n } = useTranslation();

    useEffect(() => {
        if (!open) onClose();
    }, [open, onClose]);

    return (
        <Sheet open={open} onOpenChange={onOpenChange}>
            <SheetContent
                side={i18n.dir() === "rtl" ? "left" : "right"}
                className="w-full sm:min-w-full md:min-w-[700px] space-y-5"
            >
                <SheetHeader>
                    <SheetTitle>{t("settings")}</SheetTitle>
                    <SheetDescription className="sr-only">{description}</SheetDescription>
                </SheetHeader>
                <ScrollArea dir={i18n.dir()} className="flex flex-col gap-4 h-[calc(100vh-100px)] max-h-full">
                    {children}
                </ScrollArea>
            </SheetContent>
        </Sheet>
    );
};
