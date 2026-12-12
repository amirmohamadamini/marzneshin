import { useTranslation } from "react-i18next";
import {
    SettingsInfoSkeleton,
    type SettingsDialogProps,
    SettingsDialog,
    Tabs, TabsContent, TabsList, TabsTrigger,
} from "@marzneshin/common/components";
import type { AdminType } from "../../../types";
import { AdminInfoTable } from "./admin-info";
import { AdminQuotaSettings } from "./quota-settings";

interface AdminsSettingsDialogProps extends SettingsDialogProps {
    entity: AdminType | null;
    onClose: () => void;
    isPending: boolean;
}

export function AdminsSettingsDialog({ entity, isPending, ...dialog }: AdminsSettingsDialogProps) {
    const { t } = useTranslation();
    return (
        <SettingsDialog description={entity?.username} {...dialog}>
            {isPending ? <SettingsInfoSkeleton /> : !entity ? t("notFound") :
                entity.is_sudo ? <AdminInfoTable admin={entity} /> : (
                    <Tabs key={entity.username} defaultValue="info">
                        <TabsList className="w-full">
                            <TabsTrigger className="flex-1" value="info">{t("admin_info")}</TabsTrigger>
                            <TabsTrigger className="flex-1" value="quota">{t("quota.title")}</TabsTrigger>
                        </TabsList>
                        <TabsContent value="info">
                            <AdminInfoTable admin={entity} />
                        </TabsContent>
                        <TabsContent value="quota">
                            <AdminQuotaSettings admin={entity} onCancel={() => dialog.onOpenChange(false)} />
                        </TabsContent>
                    </Tabs>
                )}
        </SettingsDialog>
    );
}
