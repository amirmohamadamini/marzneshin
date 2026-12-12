import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import {
    AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
    AlertDialogDescription, AlertDialogFooter, AlertDialogTitle, AlertDialogTrigger,
} from "@marzneshin/common/components/ui/alert-dialog";
import { Button } from "@marzneshin/common/components/ui/button";
import { Input } from "@marzneshin/common/components/ui/input";
import { fetch } from "@marzneshin/common/utils";
import { DATA_LIMIT_METRIC } from "@marzneshin/modules/users/constants";
import type { AdminType, AdminQuota, QuotaSettings } from "../../../types";
import { QuotaSummary } from "../../quota-summary";

type Props = { admin: AdminType; onCancel: () => void };

export function AdminQuotaSettings({ admin, onCancel }: Props) {
    const { t, i18n } = useTranslation();
    const client = useQueryClient();
    const quota = admin.quota;
    const [mode, setMode] = useState<QuotaSettings["mode"]>(quota?.mode ?? "actual");
    const endpoint = `/admins/${encodeURIComponent(admin.username)}/quota`;
    const update = useMutation({
        mutationFn: (settings: QuotaSettings | "reset") =>
            settings === "reset"
                ? fetch<AdminQuota>(`${endpoint}/reset`, { method: "post", retry: 0 })
                : fetch<AdminQuota>(endpoint, { method: "put", body: settings, retry: 0 }),
        onSuccess: (_, settings) => {
            client.invalidateQueries({ queryKey: ["admins"] });
            client.invalidateQueries({ queryKey: ["users"] });
            client.invalidateQueries({ queryKey: ["system", "stats"] });
            toast.success(t(settings === "reset" ? "quota.resetDone" : "quota.saved"));
            if (settings !== "reset") onCancel();
        },
    });

    function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const expiry = data.get("expires_at");
        const traffic = data.get("traffic_limit");
        update.mutate({
            mode,
            traffic_limit: traffic ? Math.round(Number(traffic) * DATA_LIMIT_METRIC) : null,
            user_limit: Number(data.get("user_limit")) || null,
            expires_at: expiry ? `${expiry}Z` : null,
            monthly: data.has("monthly"),
            warning_percent: Number(data.get("warning_percent")),
        });
    }

    return (
        <div className="space-y-4 pb-6">
            <h2 className="font-semibold"><bdi>{admin.username}</bdi></h2>
            {quota && <QuotaSummary quota={quota} />}
            <form onSubmit={save} className="rounded-lg border p-4">
                <fieldset disabled={update.isPending} className="min-w-0 space-y-4">
                    <legend className="font-medium">{t("quota.method")}</legend>
                    <div className="grid gap-2 sm:grid-cols-2">
                        {(["actual", "allocated"] as const).map((value) => (
                            <Button key={value} type="button" aria-pressed={mode === value}
                                variant={mode === value ? "secondary" : "outline"}
                                onClick={() => setMode(value)}>
                                {t(`quota.${value}`)}
                            </Button>
                        ))}
                    </div>
                    <p className="text-sm text-muted-foreground">{t(`quota.${mode}Help`)}</p>
                    <div className="grid gap-4 text-sm grid-cols-1 min-[720px]:grid-cols-2">
                        <label className="space-y-2">{t("quota.trafficLimit")}
                            <Input type="number" dir="ltr" name="traffic_limit" step="any"
                                min={1 / DATA_LIMIT_METRIC} max={Number.MAX_SAFE_INTEGER / DATA_LIMIT_METRIC}
                                required={mode === "allocated"}
                                placeholder={mode === "actual" ? t("unlimited") : t("quota.required")}
                                defaultValue={quota?.traffic_limit ? quota.traffic_limit / DATA_LIMIT_METRIC : ""} />
                        </label>
                        <label className="space-y-2">{t("quota.userLimit")}
                            <Input type="number" dir="ltr" name="user_limit" min="1" max="2147483647"
                                placeholder={t("unlimited")} defaultValue={quota?.user_limit ?? ""} />
                        </label>
                        <label className="min-w-0 space-y-2">{t("quota.expiry")} (UTC)
                            <Input type="datetime-local" dir="ltr" name="expires_at" step="1"
                                defaultValue={quota?.expires_at?.slice(0, 19) ?? ""} />
                        </label>
                        <label className="space-y-2">{t("quota.threshold")}
                            <Input type="number" dir="ltr" name="warning_percent" required
                                min="1" max="100" defaultValue={quota?.warning_percent ?? 80} />
                        </label>
                    </div>
                    <label className="flex items-center gap-2 text-sm">
                        <input type="checkbox" name="monthly" defaultChecked={quota?.monthly ?? false} />
                        {t("quota.monthly")}
                    </label>
                    <p className="text-sm text-muted-foreground">{t("quota.help")}</p>
                    {update.isError && <p role="alert" className="text-sm text-destructive">{update.error.message}</p>}
                    <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
                        {quota && <AlertDialog>
                            <AlertDialogTrigger asChild>
                                <Button type="button" variant="secondary-destructive">{t("quota.reset")}</Button>
                            </AlertDialogTrigger>
                            <AlertDialogContent dir={i18n.dir()}>
                                <AlertDialogTitle>{t("quota.reset")}</AlertDialogTitle>
                                <AlertDialogDescription>{t("quota.confirm", { name: admin.username })}</AlertDialogDescription>
                                <AlertDialogFooter>
                                    <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
                                    <AlertDialogAction onClick={() => update.mutate("reset")}>{t("quota.reset")}</AlertDialogAction>
                                </AlertDialogFooter>
                            </AlertDialogContent>
                        </AlertDialog>}
                        <div className="ms-auto flex gap-2">
                            <Button type="button" variant="outline" onClick={onCancel}>{t("cancel")}</Button>
                            <Button type="submit">{t("quota.save")}</Button>
                        </div>
                    </div>
                </fieldset>
            </form>
        </div>
    );
}
