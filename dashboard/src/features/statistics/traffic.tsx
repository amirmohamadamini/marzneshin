import { format as prettyBytes } from "@chbphone55/pretty-bytes";
import { useTranslation } from "react-i18next";
import { Bar, BarChart, CartesianGrid, Tooltip, XAxis, YAxis } from "recharts";
import { Card } from "@marzneshin/common/components";
import { ChartContainer } from "@marzneshin/common/components/ui/chart";
import type { Overview } from "./overview.query";

export function bytes(value: number) {
    const [amount, unit] = prettyBytes(value);
    return amount + "\u00a0" + unit;
}

export function TrafficChart({ series, days }: { series: Overview["series"]; days: number }) {
    const { t, i18n } = useTranslation();
    const format = new Intl.DateTimeFormat(i18n.language, {
        timeZone: "UTC",
        ...(days === 1
            ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }
            : { month: "short", day: "numeric" }),
    });
    const date = (timestamp: number) => format.format(timestamp * 1000);

    return (
        <Card className="p-4">
            <h2 className="font-bold">{t("stats.trend")}</h2>
            <p className="text-sm text-muted-foreground">{t("stats.period")}</p>
            <div dir="ltr">
                <ChartContainer
                    config={{ traffic: { color: "hsl(var(--chart-1))" } }}
                    className="mt-4 aspect-auto h-52 w-full"
                >
                    <BarChart accessibilityLayer data={series} margin={{ right: 12, top: 10 }}>
                        <CartesianGrid vertical={false} />
                        <XAxis
                            dataKey="timestamp"
                            tickFormatter={date}
                            tickLine={false}
                            minTickGap={20}
                            axisLine={false}
                        />
                        <YAxis
                            width={94}
                            tickFormatter={bytes}
                            allowDecimals={false}
                            axisLine={false}
                            tickLine={false}
                        />
                        <Tooltip
                            labelFormatter={date}
                            formatter={(v: number) => [bytes(v), t("stats.traffic")]}
                            cursor={{ fill: "hsl(var(--muted))" }}
                            contentStyle={{
                                background: "hsl(var(--card))",
                                borderColor: "hsl(var(--border))",
                                borderRadius: 8,
                            }}
                        />
                        <Bar
                            dataKey="traffic"
                            fill="var(--color-traffic)"
                            radius={[4, 4, 0, 0]}
                            maxBarSize={64}
                            isAnimationActive={false}
                        />
                    </BarChart>
                </ChartContainer>
            </div>
        </Card>
    );
}

export function Ranking({ title, rows }: { title: string; rows: { label: string; traffic: number }[] }) {
    const { t } = useTranslation();
    const top = rows.filter((row) => row.traffic > 0).slice(0, 10);
    return (
        <Card className="min-w-0 p-4">
            <h2 className="mb-2 font-bold">{title}</h2>
            {!top.length && <p className="text-sm text-muted-foreground">{t("stats.empty")}</p>}
            {top.map(({ label, traffic }, index) => (
                <div key={index} className="flex items-center gap-3 border-b py-3 text-sm last:border-0">
                    <bdi title={label} className="w-1/3 truncate">
                        {label}
                    </bdi>
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
                        <div
                            className="h-full rounded-full bg-teal-500"
                            style={{ width: (100 * traffic) / top[0].traffic + "%" }}
                        />
                    </div>
                    <bdi dir="ltr" className="tabular-nums">
                        {bytes(traffic)}
                    </bdi>
                </div>
            ))}
        </Card>
    );
}
