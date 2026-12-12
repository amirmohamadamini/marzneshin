import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Button } from "@marzneshin/common/components/ui/button";
import { Card } from "@marzneshin/common/components/ui/card";
import { Input } from "@marzneshin/common/components/ui/input";
import { fetch } from "@marzneshin/common/utils";
import { useAdminsQuery } from "@marzneshin/modules/admins/api/admins.query";
import { useServicesQuery } from "@marzneshin/modules/services/api/services.query";

type Candidate = {
    id: number;
    username: string;
    admin_username: string | null;
    status: string;
    since: string | null;
};
type Preview = { items: Candidate[]; token: string; excluded: number; active: number; truncated: boolean };
type Result = { deleted: number; pending_nodes: number };
const statuses = ["disabled", "expired", "limited", "all"] as const;
const selectStyle = "block w-full rounded-md border bg-background p-2 text-sm";
const maxSelection = 200;

export function cleanupCsv(items: Candidate[]) {
    const quote = (s: string | null) => '"' + (s ?? "").replace(/^\s*[=+@\-\t\r\n]/, "'$&").replace(/"/g, '""') + '"';
    return ["id,username,admin_username,status,since", ...items.map(row =>
        [String(row.id), row.username, row.admin_username, row.status, row.since].map(quote).join(",")
    )].join("\r\n");
}

function download(items: Candidate[]) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(["\uFEFF", cleanupCsv(items)], { type: "text/csv;charset=utf-8" }));
    link.download = "cleanup-preview.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function message(error: Error & { data?: { detail?: unknown }; status?: number }, conflict: string) {
    if (error.status === 409) return conflict;
    return typeof error.data?.detail === "string" ? error.data.detail : error.message;
}

type SelectorProps = {
    kind: "admin" | "service";
    options: { id: number; label: string }[];
    value: string;
    onSelect: (value: string) => void;
    search: string;
    onSearch: (value: string) => void;
    more: boolean;
    loading: boolean;
    required?: boolean;
};

function ScopeSelector({ kind, options, value, onSelect, search, onSearch, more, loading, required }: SelectorProps) {
    const { t } = useTranslation();
    const mustChoose = required || !!search;
    const prompt = kind === "admin"
        ? (mustChoose ? "cleanup.choose" : "cleanup.anyAdmin")
        : (mustChoose ? "cleanup.chooseService" : "cleanup.anyService");
    return (
        <div className="min-w-0 space-y-2">
            {(search || more) && <label className="block">{t(`cleanup.${kind}Search`)}
                <Input type="search" value={search} onChange={event => {
                    onSelect("");
                    onSearch(event.target.value);
                }} />
            </label>}
            <label className="block">{t(`cleanup.${kind}`)}
                <select className={selectStyle} required={mustChoose} value={value} onChange={e => onSelect(e.target.value)}>
                    <option value="">{t(prompt)}</option>
                    {options.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
                </select>
            </label>
            {!loading && !options.length && <p role="status">{t("cleanup.empty")}</p>}
        </div>
    );
}

const CandidateTable = memo(function CandidateTable({ items, ids, selection, select }: {
    items: Candidate[];
    ids: number[];
    selection: Set<number>;
    select: (ids: number[]) => void;
}) {
    const { t } = useTranslation();
    return (
        <div className="max-h-72 overflow-auto rounded-md border">
            <table className="w-full whitespace-nowrap text-start">
                <thead className="sticky top-0 bg-muted"><tr>
                    {["user", "admin", "status", "since"].map(key =>
                        <th key={key} className="p-2 text-start">{t(`cleanup.${key}`)}</th>)}
                </tr></thead>
                <tbody>{items.map(row => {
                    const selected = selection.has(row.id);
                    return <tr key={row.id} className="border-t">
                        <td className="p-2"><label className="flex items-center gap-2">
                            <input type="checkbox" checked={selected} disabled={!selected && selection.size >= maxSelection}
                                onChange={() => select(selected ? ids.filter(id => id !== row.id) : [...ids, row.id])} />
                            <bdi>{row.username}</bdi>
                        </label></td>
                        <td className="p-2"><bdi>{row.admin_username ?? "—"}</bdi></td>
                        <td className="p-2">{t(`cleanup.${row.status}`, { defaultValue: row.status })}</td>
                        <td className="p-2"><bdi>{row.since?.slice(0, 10) ?? "—"}</bdi></td>
                    </tr>;
                })}</tbody>
            </table>
        </div>
    );
});

export function CleanupWidget() {
    const { t } = useTranslation();
    const client = useQueryClient();
    const [adminSearch, setAdminSearch] = useState("");
    const [serviceSearch, setServiceSearch] = useState("");
    const admins = useAdminsQuery({ page: 1, size: 100, filters: { username: adminSearch } });
    const services = useServicesQuery({ page: 1, size: 100, filters: { username: serviceSearch } });
    const [admin, setAdmin] = useState("");
    const [service, setService] = useState("");
    const [status, setStatus] = useState<typeof statuses[number]>("disabled");
    const [months, setMonths] = useState("6");
    const [ids, setIds] = useState<number[]>([]);
    const [count, setCount] = useState("");
    const [name, setName] = useState("");
    const [acknowledged, setAcknowledged] = useState(false);
    const all = status === "all";
    const owner = admins.data.entities.find(a => String(a.id) === admin);
    const filters = {
        status, admin_id: Number(admin) || null, service_id: Number(service) || null,
        months: all ? null : Number(months),
    };

    const preview = useMutation({
        mutationFn: () => fetch<Preview>("/cleanup/preview", { method: "post", body: filters, retry: 0 }),
    });
    const execute = useMutation({
        mutationFn: (token: string) => fetch<Result>("/cleanup/execute", {
            method: "post", retry: 0,
            body: { filters, token, ids, confirm_count: Number(count), confirm_admin: all ? name : null },
        }),
        onSettled: () => {
            preview.reset();
            for (const key of ["users", "admins", "services", "system"]) {
                client.invalidateQueries({ queryKey: [key] });
            }
        },
    });
    const busy = preview.isPending || execute.isPending;
    const error = preview.error || execute.error || admins.error || services.error;
    const data = preview.data;
    const selection = useMemo(() => new Set(ids), [ids]);
    const activeSelected = useMemo(() =>
        data?.items.filter(row => row.status === "active" && selection.has(row.id)).length ?? 0,
    [data, selection]);
    const expiresAt = data ? (Number(data.token.split(".")[0]) + 300) * 1000 : 0;
    const [expired, setExpired] = useState(false);
    useEffect(() => {
        if (!expiresAt) return;
        const timer = setTimeout(() => setExpired(true), Math.max(0, expiresAt - Date.now()));
        return () => clearTimeout(timer);
    }, [expiresAt]);
    const confirmed = !expired && acknowledged && ids.length > 0 && count === String(ids.length) && (!all || name === owner?.username);

    function reset() {
        preview.reset();
        execute.reset();
        setExpired(false);
        select([]);
    }

    const select = useCallback((selection: number[]) => {
        setIds(selection);
        setAcknowledged(false);
        setCount("");
        setName("");
    }, []);

    return (
        <Card className="min-w-0 self-start space-y-4 p-4">
            <h2 className="font-semibold">{t("cleanup.title")}</h2>
            <form onSubmit={event => {
                event.preventDefault();
                reset();
                preview.mutate();
            }}>
                <fieldset disabled={busy} onChange={reset} className="grid min-w-0 gap-3 text-sm sm:grid-cols-2">
                    <label>{t("cleanup.status")}
                        <select className={selectStyle} value={status} onChange={e => setStatus(e.target.value as typeof status)}>
                            {statuses.map(s => <option key={s} value={s}>{t(`cleanup.${s}`)}</option>)}
                        </select>
                    </label>
                    {!all && <label>{t("cleanup.months")}
                        <Input type="number" min={1} max={120} required value={months} onChange={e => setMonths(e.target.value)} />
                    </label>}
                    <ScopeSelector kind="admin" required={all} value={admin} onSelect={setAdmin}
                        search={adminSearch} onSearch={setAdminSearch} more={admins.data.pageCount > 1}
                        loading={admins.isFetching} options={admins.data.entities.map(a => ({ id: a.id, label: a.username }))} />
                    <ScopeSelector kind="service" value={service} onSelect={setService}
                        search={serviceSearch} onSearch={setServiceSearch} more={services.data.pageCount > 1}
                        loading={services.isFetching} options={services.data.entities.map(s => ({ id: s.id, label: s.name }))} />
                    {all && <p className="text-destructive sm:col-span-2">{t("cleanup.allWarning")}</p>}
                    <Button disabled={all && !owner} type="submit">{t(data ? "cleanup.refresh" : "cleanup.preview")}</Button>
                </fieldset>
            </form>
            {busy && <p role="status">{t("cleanup.wait")}</p>}
            {error && <p role="alert" className="text-destructive">{message(error, t("cleanup.conflict"))}</p>}
            {execute.data && <p role="status">{t("cleanup.done", { ...execute.data })}</p>}
            {!!execute.data?.pending_nodes && <p role="alert" className="font-medium text-destructive">
                {t("cleanup.pending", { total: execute.data.pending_nodes })}
            </p>}
            {data && <fieldset disabled={busy} className="min-w-0 space-y-3 border-t pt-3 text-sm">
                <p role="status">{t("cleanup.summary", { total: data.items.length, excluded: data.excluded, active: data.active })}</p>
                {data.excluded > 0 && <p className="text-muted-foreground">{t("cleanup.exclusions")}</p>}
                {expired ? <p role="alert" className="text-destructive">{t("cleanup.conflict")}</p> :
                    <p>{t("cleanup.expires", { time: new Date(expiresAt).toLocaleTimeString() })}</p>}
                {data.truncated && <p>{t("cleanup.truncated")}</p>}
                {!!data.items.length && <>
                    <div className="flex flex-wrap gap-2">
                        <Button variant="outline" onClick={() => select(data.items.slice(0, maxSelection).map(row => row.id))}>
                            {data.items.length > maxSelection ? t("cleanup.first", { max: maxSelection }) : t("cleanup.selectAll")}
                        </Button>
                        <Button variant="outline" disabled={!ids.length} onClick={() => select([])}>{t("cleanup.clear")}</Button>
                        <Button variant="outline" onClick={() => download(data.items)}>{t("cleanup.csv")}</Button>
                    </div>
                    <CandidateTable items={data.items} ids={ids} selection={selection} select={select} />
                    {activeSelected > 0 && <p className="font-medium text-destructive">
                        {t("cleanup.activeSelected", { total: activeSelected })}
                    </p>}
                    <p>{t("cleanup.selected", { total: ids.length, max: maxSelection })}</p>
                    {!!ids.length && <>
                        <label className="flex items-center gap-2 font-medium text-destructive">
                            <input type="checkbox" checked={acknowledged} onChange={e => setAcknowledged(e.target.checked)} />
                            {t("cleanup.warning")}
                        </label>
                        <label className="block">{t("cleanup.count", { total: ids.length })}
                            <Input inputMode="numeric" value={count} onChange={e =>
                                setCount(e.target.value.replace(/[۰-۹٠-٩]/g, digit => String(digit.charCodeAt(0) % 16)))} />
                        </label>
                        {all && <label className="block">{t("cleanup.name", { name: owner?.username })}
                            <Input autoComplete="off" value={name} onChange={e => setName(e.target.value)} />
                        </label>}
                        <Button variant="destructive" disabled={!confirmed} onClick={() => execute.mutate(data.token)}>
                            {t("cleanup.delete")}
                        </Button>
                    </>}
                </>}
            </fieldset>}
        </Card>
    );
}
