import { Skeleton } from "@marzneshin/common/components/ui/skeleton";
import { useTranslation } from "react-i18next";

export function UsageGraphSkeleton() {
    const { t } = useTranslation();
    return (
        <div role="status" className="space-y-4 rounded-lg border p-4">
            <span className="sr-only">{t("stats.loading")}</span>
            <div className="flex items-center justify-between">
                <Skeleton className="h-6 w-1/3" />
                <Skeleton className="h-8 w-1/4" />
            </div>
            <Skeleton className="h-[320px] w-full" />
            <Skeleton className="h-8 w-28" />
        </div>
    );
}
