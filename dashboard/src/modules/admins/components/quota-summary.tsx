import { format } from "@chbphone55/pretty-bytes";
import { useTranslation } from "react-i18next";
import { Badge } from "@marzneshin/common/components/ui/badge";
import { Card } from "@marzneshin/common/components/ui/card";
import type { AdminQuota } from "../types";

function bytes(value: number) {
    const [amount, unit] = format(value);
    return `${amount} ${unit}`;
}

export function QuotaStatus({ status }: Pick<AdminQuota, "status">) {
    const { t } = useTranslation();
    const variant = {
        active: "positive", warning: "warning", capacity: "warning",
        expired: "destructive", limited: "destructive",
    } as const;
    return <Badge variant={variant[status]}>{t(`quota.status.${status}`)}</Badge>;
}

export function QuotaMeter({ quota, users = false }: { quota: AdminQuota; users?: boolean }) {
    const { t } = useTranslation();
    const used = users ? quota.user_count : quota.used_traffic +
        (quota.mode === "allocated" ? quota.reserved_traffic : 0);
    const limit = users ? quota.user_limit : quota.traffic_limit;
    const value = users ? String : bytes;
    const warning = limit !== null && used >= limit * (users ? 1 : quota.warning_percent / 100);
    return (
        <div className="space-y-2 tabular-nums">
            <bdi dir="ltr" className="font-semibold">
                {value(used)} / {limit === null ? "∞" : value(limit)}
            </bdi>
            {limit !== null && (
                <>
                    <div className="h-1.5 rounded-full bg-muted overflow-hidden">
                        <div
                            className={`h-full rounded-full ${warning ? "bg-amber-500" : users ? "bg-teal-500" : "bg-sky-500"}`}
                            style={{ width: `${Math.min(100, used * 100 / limit)}%` }}
                        />
                    </div>
                    <p className="text-xs text-muted-foreground">
                        {t("quota.remaining", { amount: value(Math.max(0, limit - used)) })}
                    </p>
                </>
            )}
        </div>
    );
}

export function QuotaSummary({ quota }: { quota: AdminQuota }) {
    const { t } = useTranslation();
    return (
        <Card className="space-y-4 p-4">
            <div className="flex items-center justify-between gap-2">
                <h2 className="font-semibold">{t("quota.account")}</h2>
                <QuotaStatus status={quota.status} />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
                <div>
                    <p className="mb-1 text-sm text-muted-foreground">{t(`quota.${quota.mode}`)}</p>
                    <QuotaMeter quota={quota} />
                </div>
                <div>
                    <p className="mb-1 text-sm text-muted-foreground">{t("users")}</p>
                    <QuotaMeter quota={quota} users />
                </div>
            </div>
            {quota.mode === "allocated" && (
                <p className="text-sm">{t("quota.breakdown", {
                    used: bytes(quota.used_traffic), reserved: bytes(quota.reserved_traffic),
                })}</p>
            )}
            <div className="flex flex-wrap justify-between gap-2 border-t pt-3 text-sm text-muted-foreground">
                <span>{t("quota.expiry")} · <bdi>{quota.expires_at?.slice(0, 10) ?? t("never")}</bdi></span>
                <span>{quota.monthly ? t("quota.monthly") : t("quota.noReset")}</span>
            </div>
            {(quota.status === "expired" || quota.status === "limited") && (
                <p className="text-sm font-medium text-destructive">{t("quota.paused")}</p>
            )}
        </Card>
    );
}
