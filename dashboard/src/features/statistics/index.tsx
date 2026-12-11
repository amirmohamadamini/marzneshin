import { useState } from "react";
import { useTranslation } from "react-i18next";
import { RefreshCw } from "lucide-react";
import {
    Button,
    Card,
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@marzneshin/common/components";
import { useAuth } from "@marzneshin/modules/auth";
import { useOverview, type AdminStats } from "./overview.query";
import { bytes, Ranking, TrafficChart } from "./traffic";

const metrics = ["total", "active", "online", "expired", "limited"] as const;

function AdminComparison({
    admins,
    selected,
    select,
}: {
    admins: AdminStats[];
    selected?: number;
    select: (id?: number) => void;
}) {
    const { t } = useTranslation();
    const [sort, setSort] = useState<(typeof metrics)[number] | "traffic">("traffic");
    const sorted = [...admins].sort((a, b) => b[sort] - a[sort]);
    const peak = admins.reduce((max, a) => Math.max(max, a.traffic), 1);
    return (
        <Card className="min-w-0 overflow-hidden">
            <div className="p-4">
                <h2 className="font-bold">{t("stats.compare")}</h2>
                <p className="text-sm text-muted-foreground">{t("stats.compareHint")}</p>
            </div>
            <div className="max-h-80 overflow-auto">
                <Table className="whitespace-nowrap tabular-nums">
                    <TableHeader>
                        <TableRow>
                            <TableHead className="sticky start-0 bg-card text-start">
                                {t("stats.admin")}
                            </TableHead>
                            {[...metrics, "traffic" as const].map((key) => (
                                <TableHead
                                    key={key}
                                    className="text-end"
                                    aria-sort={sort === key ? "descending" : "none"}
                                >
                                    <button className="hover:text-foreground" onClick={() => setSort(key)}>
                                        {t("stats." + key)}
                                        {sort === key && " ↓"}
                                    </button>
                                </TableHead>
                            ))}
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {sorted.map((a) => (
                            <TableRow
                                key={a.id ?? "unassigned"}
                                data-state={selected === a.id ? "selected" : undefined}
                            >
                                <TableCell className="sticky start-0 bg-card py-2">
                                    {a.id == null ? (
                                        t("stats.unassigned")
                                    ) : (
                                        <button
                                            className="font-bold text-blue-600 hover:underline dark:text-blue-400"
                                            aria-pressed={selected === a.id}
                                            onClick={() =>
                                                select(selected === a.id ? undefined : (a.id ?? undefined))
                                            }
                                        >
                                            <bdi>{a.username}</bdi>
                                        </button>
                                    )}
                                </TableCell>
                                {metrics.map((key) => (
                                    <TableCell className="py-3 text-end" key={key}>
                                        {a[key]}
                                    </TableCell>
                                ))}
                                <TableCell className="py-3 text-end">
                                    <bdi dir="ltr">{bytes(a.traffic)}</bdi>
                                    <div className="mt-1 h-1 min-w-24 rounded bg-muted">
                                        <div
                                            className="h-full rounded bg-blue-500"
                                            style={{ width: (a.traffic / peak) * 100 + "%" }}
                                        />
                                    </div>
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </div>
        </Card>
    );
}

export function StatisticsPage() {
    const { t, i18n } = useTranslation();
    const sudo = useAuth((state) => state.isSudo());
    const ranges = [
        [1, t("stats.range1")],
        [7, t("stats.range7")],
        [30, t("stats.range30")],
        [90, t("stats.range90")],
    ] as const;
    const [days, setDays] = useState(7);
    const [adminId, setAdminId] = useState<number>();
    const { data, isFetching, isError, refetch } = useOverview(days, sudo ? adminId : undefined, sudo);
    const visible = data?.admins.filter((a) => adminId === undefined || a.id === adminId) ?? [];
    const count = (metric: (typeof metrics)[number]) => visible.reduce((n, a) => n + a[metric], 0);
    const cards = [
        [t("stats.total"), count("total"), t("stats.active") + " · " + count("active")],
        [t("stats.online"), count("online"), t("stats.recent")],
        [t("stats.expired"), count("expired"), t("stats.limited") + " · " + count("limited")],
        [t("stats.traffic"), bytes(data?.traffic ?? 0), t("stats.combined")],
    ];

    return (
        <div
            dir={i18n.dir()}
            className="grid min-h-0 w-full min-w-0 grid-cols-1 auto-rows-max content-start gap-4 overflow-y-auto p-4 md:p-6"
        >
            <div className="flex flex-wrap items-center justify-between gap-3">
                <h1 className="text-2xl font-bold">{t("statistics")}</h1>
                <div className="flex w-full flex-wrap items-center justify-between gap-2 sm:w-auto">
                    {sudo && (
                        <select
                            aria-label={t("stats.admin")}
                            value={adminId ?? ""}
                            className="h-10 w-full rounded-md border bg-background px-2 text-sm sm:w-44"
                            onChange={(e) => setAdminId(e.target.value ? Number(e.target.value) : undefined)}
                        >
                            <option value="">{t("stats.all")}</option>
                            {adminId != null && !data && (
                                <option value={adminId}>
                                    {t("stats.admin")} #{adminId}
                                </option>
                            )}
                            {data?.admins.map(
                                (a) =>
                                    a.id != null && (
                                        <option key={a.id} value={a.id}>
                                            {a.username}
                                        </option>
                                    ),
                            )}
                        </select>
                    )}
                    <div className="flex rounded-lg border p-1">
                        {ranges.map(([d, label]) => (
                            <Button
                                size="sm"
                                key={d}
                                variant={days === d ? "secondary" : "ghost"}
                                className="h-8 px-2.5"
                                aria-pressed={days === d}
                                onClick={() => setDays(d)}
                            >
                                {label}
                            </Button>
                        ))}
                    </div>
                    <Button
                        size="icon"
                        variant="outline"
                        aria-label={t("stats.refresh")}
                        disabled={isFetching}
                        onClick={() => refetch()}
                    >
                        <RefreshCw className={isFetching ? "size-4 animate-spin" : "size-4"} />
                    </Button>
                </div>
            </div>
            {isError ? (
                <div role="alert" className="flex items-center gap-4">
                    {t("stats.error")}
                    <Button variant="outline" onClick={() => refetch()}>
                        {t("stats.retry")}
                    </Button>
                </div>
            ) : !data ? (
                <p role="status">{t("stats.loading")}</p>
            ) : (
                <>
                    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                        {cards.map(([label, value, hint]) => (
                            <Card className="p-4" key={label}>
                                <h2 className="text-sm">{label}</h2>
                                <div className="my-1 text-xl font-bold tabular-nums sm:text-2xl">
                                    <bdi>{value}</bdi>
                                </div>
                                <p className="text-xs text-muted-foreground">{hint}</p>
                            </Card>
                        ))}
                    </div>
                    {sudo && <AdminComparison admins={data.admins} selected={adminId} select={setAdminId} />}
                    <TrafficChart days={days} series={data.series} />
                    <div className={sudo ? "grid gap-4 md:grid-cols-2" : "grid gap-4"}>
                        <Ranking
                            title={t("stats.topUsers")}
                            rows={data.users.map((u) => ({ label: u.username, traffic: u.traffic }))}
                        />
                        {sudo && (
                            <Ranking
                                title={t("stats.topNodes")}
                                rows={data.nodes.map((n) => ({
                                    label: n.name ?? t("stats.unassigned"),
                                    traffic: n.traffic,
                                }))}
                            />
                        )}
                    </div>
                </>
            )}
        </div>
    );
}
