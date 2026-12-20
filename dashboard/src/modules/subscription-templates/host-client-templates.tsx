import { useEffect, useMemo, useState } from "react";
import { useFormContext, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { FormMessage } from "@marzneshin/common/components";
import {
    fetchHostGenerated,
    type HostGenerated,
    lintOverride,
    type TemplateFormat,
    useTemplatesQuery,
} from "./api";
import { CodeEditor, IssueList } from "./code-editor";
import { PreviewPanel } from "./preview-panel";
import { useDebouncedLint } from "./use-lint";

const selectStyle = "block w-full rounded-md border bg-background p-2 text-sm";

const parseOverride = (value: unknown): Record<string, unknown> | null => {
    if (value === null || value === undefined || value === "") return null;
    if (typeof value !== "string") return value as Record<string, unknown>;
    const parsed = JSON.parse(value);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed))
        throw new Error("not an object");
    return Object.keys(parsed).length ? parsed : null;
};

/** Host override field: edited as JSON text, sent as an object. */
export const ClientOverrideSchema = z
    .any()
    .nullable()
    .optional()
    .transform((value, ctx) => {
        try {
            return parseOverride(value);
        } catch {
            ctx.addIssue({
                code: z.ZodIssueCode.custom,
                message: "The override must be a valid JSON object",
            });
            return z.NEVER;
        }
    });

const asText = (value: unknown) =>
    value === null || value === undefined
        ? ""
        : typeof value === "string"
          ? value
          : JSON.stringify(value, null, 2);

const tryParse = (value: unknown) => {
    try {
        return parseOverride(value);
    } catch {
        return undefined;
    }
};

const lockedKeys: Record<"sing-box" | "clash", string[]> = {
    "sing-box": ["type", "tag", "detour", "uuid", "password"],
    clash: ["name", "type", "uuid", "password", "dialer-proxy"],
};

const OverrideEditor = ({
    name,
    format,
    generated,
}: {
    name: "sing_box_override" | "clash_override";
    format: TemplateFormat;
    generated: Record<string, unknown> | null | undefined;
}) => {
    const { t } = useTranslation();
    const form = useFormContext();
    const value = useWatch({ name });
    const [text, setText] = useState(() => asText(value));
    const parsed = tryParse(text);
    const lint = useDebouncedLint(
        parsed,
        (override) => lintOverride(format, override),
        parsed !== undefined && parsed !== null,
    );

    return (
        <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
                {t("page.subscription-templates.override-help", {
                    locked: lockedKeys[format as "sing-box" | "clash"].join(", "),
                })}
            </p>
            {generated !== undefined && (
                <>
                    <h5 className="text-sm font-medium">
                        {t("page.subscription-templates.generated")}
                    </h5>
                    <CodeEditor
                        readOnly
                        height="20vh"
                        language="json"
                        value={
                            generated
                                ? JSON.stringify(generated, null, 2)
                                : t("page.subscription-templates.not-supported")
                        }
                    />
                </>
            )}
            <h5 className="text-sm font-medium">
                {t("page.subscription-templates.override")}
            </h5>
            <CodeEditor
                height="20vh"
                language="json"
                value={text}
                issues={lint.issues}
                onChange={(v) => {
                    setText(v);
                    form.setValue(name, v, { shouldDirty: true });
                }}
            />
            {parsed === undefined && (
                <p className="text-sm text-destructive">
                    {t("page.subscription-templates.invalid-json")}
                </p>
            )}
            <IssueList issues={lint.issues} />
            {generated && parsed && (
                <>
                    <h5 className="text-sm font-medium">
                        {t("page.subscription-templates.merged")}
                    </h5>
                    <CodeEditor
                        readOnly
                        height="20vh"
                        language="json"
                        value={JSON.stringify(
                            merge(
                                generated,
                                Object.fromEntries(
                                    Object.entries(parsed).filter(
                                        ([key]) =>
                                            !lockedKeys[
                                                format as "sing-box" | "clash"
                                            ].includes(key),
                                    ),
                                ),
                            ),
                            null,
                            2,
                        )}
                    />
                </>
            )}
            <FormMessage>
                {String(form.formState.errors[name]?.message ?? "")}
            </FormMessage>
        </div>
    );
};

/** Same rule as the panel: objects merge, null removes, the rest replaces. */
const merge = (
    base: Record<string, unknown>,
    override: Record<string, unknown>,
): Record<string, unknown> => {
    const result: Record<string, unknown> = { ...base };
    for (const [key, value] of Object.entries(override)) {
        const current = result[key];
        if (value === null) delete result[key];
        else if (
            typeof value === "object" &&
            !Array.isArray(value) &&
            current &&
            typeof current === "object" &&
            !Array.isArray(current)
        )
            result[key] = merge(
                current as Record<string, unknown>,
                value as Record<string, unknown>,
            );
        else result[key] = value;
    }
    return result;
};

const tabs = ["xray", "sing-box", "clash"] as const;

export const HostClientTemplates = () => {
    const { t } = useTranslation();
    const form = useFormContext();
    const hostId: number | undefined = useWatch({ name: "id" });
    const xrayTemplateId = useWatch({ name: "xray_template_id" });
    const singBox = useWatch({ name: "sing_box_override" });
    const clash = useWatch({ name: "clash_override" });
    const { data: templates } = useTemplatesQuery();
    const [tab, setTab] = useState<(typeof tabs)[number]>("xray");
    const [generated, setGenerated] = useState<HostGenerated | null>(null);

    useEffect(() => {
        if (hostId === undefined) return;
        fetchHostGenerated(hostId)
            .then(setGenerated)
            .catch(() => setGenerated(null));
    }, [hostId]);

    const hostDraft = useMemo(() => {
        if (hostId === undefined) return undefined;
        const sing = tryParse(singBox);
        const cl = tryParse(clash);
        if (sing === undefined || cl === undefined) return undefined;
        return {
            host_id: hostId,
            xray_template_id: xrayTemplateId ?? null,
            sing_box_override: sing,
            clash_override: cl,
        };
    }, [hostId, xrayTemplateId, singBox, clash]);

    const xrayTemplates = templates.filter((tpl) => tpl.format === "xray");

    return (
        <div className="space-y-3">
            <div role="tablist" className="flex gap-1">
                {tabs.map((name) => (
                    <button
                        key={name}
                        type="button"
                        role="tab"
                        aria-selected={tab === name}
                        className={`px-3 py-1 rounded-md text-sm border ${tab === name ? "bg-primary text-primary-foreground" : ""}`}
                        onClick={() => setTab(name)}
                    >
                        {name === "xray" ? "Xray" : name === "sing-box" ? "sing-box" : "Clash"}
                    </button>
                ))}
            </div>
            {tab === "xray" && (
                <div className="space-y-2">
                    <select
                        aria-label={t("page.subscription-templates.xray-template")}
                        className={selectStyle}
                        value={xrayTemplateId ?? ""}
                        onChange={(e) =>
                            form.setValue(
                                "xray_template_id",
                                e.target.value ? Number(e.target.value) : null,
                                { shouldDirty: true },
                            )
                        }
                    >
                        <option value="">
                            {t("page.subscription-templates.panel-default")}
                        </option>
                        {xrayTemplates.map((tpl) => (
                            <option key={tpl.id} value={tpl.id}>
                                {tpl.name}
                            </option>
                        ))}
                    </select>
                    {generated && (
                        <>
                            <h5 className="text-sm font-medium">
                                {t("page.subscription-templates.generated")}
                            </h5>
                            <CodeEditor
                                readOnly
                                height="20vh"
                                language="json"
                                value={
                                    generated.xray ??
                                    t("page.subscription-templates.not-supported")
                                }
                            />
                        </>
                    )}
                </div>
            )}
            {tab === "sing-box" && (
                <OverrideEditor
                    name="sing_box_override"
                    format="sing-box"
                    generated={hostId === undefined ? undefined : generated?.sing_box ?? null}
                />
            )}
            {tab === "clash" && (
                <OverrideEditor
                    name="clash_override"
                    format="clash"
                    generated={
                        hostId === undefined
                            ? undefined
                            : generated?.clash_meta ?? generated?.clash ?? null
                    }
                />
            )}
            {hostDraft ? (
                <>
                    <h5 className="text-sm font-medium">
                        {t("page.subscription-templates.preview-title")}
                    </h5>
                    <PreviewPanel
                        host={hostDraft}
                        defaultClient={tab === "clash" ? "clash-meta" : tab}
                    />
                </>
            ) : (
                hostId === undefined && (
                    <p className="text-sm text-muted-foreground">
                        {t("page.subscription-templates.save-host-first")}
                    </p>
                )
            )}
        </div>
    );
};
