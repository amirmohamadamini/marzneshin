import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { SectionWidget } from "@marzneshin/common/components";
import { Button } from "@marzneshin/common/components/ui/button";
import { Input } from "@marzneshin/common/components/ui/input";
import { Switch } from "@marzneshin/common/components/ui/switch";
import {
    createTemplate,
    deleteTemplate,
    fetchBuiltin,
    fetchTemplate,
    issuesFromError,
    languageOf,
    type LintIssue,
    lintTemplate,
    type TemplateFormat,
    templateFormats,
    templatesQueryKey,
    updateTemplate,
    useTemplatesQuery,
} from "./api";
import { CodeEditor, IssueList } from "./code-editor";
import { PreviewPanel } from "./preview-panel";
import { useDebouncedLint } from "./use-lint";

const selectStyle = "block w-full rounded-md border bg-background p-2 text-sm";
const NEW = "new";

const formatLabel: Record<TemplateFormat, string> = {
    xray: "Xray",
    "sing-box": "sing-box",
    clash: "Clash / Clash Meta",
};

export const SubscriptionTemplatesWidget = () => {
    const { t } = useTranslation();
    const queryClient = useQueryClient();
    const { data: templates } = useTemplatesQuery();
    const [format, setFormat] = useState<TemplateFormat>("xray");
    const [selected, setSelected] = useState<string>(NEW);
    const [name, setName] = useState("");
    const [isDefault, setIsDefault] = useState(false);
    const [content, setContent] = useState("");
    const [saveIssues, setSaveIssues] = useState<LintIssue[]>([]);
    const [saving, setSaving] = useState(false);

    const lint = useDebouncedLint(
        { format, content },
        (i) => lintTemplate(i.format, i.content),
        content.trim().length > 0,
    );
    const issues = saveIssues.length ? saveIssues : lint.issues;
    const forFormat = templates.filter((tpl) => tpl.format === format);

    const loadBuiltin = () =>
        fetchBuiltin(format).then((b) => setContent(b.content));

    useEffect(() => {
        setSaveIssues([]);
        if (selected === NEW) {
            setName("");
            setIsDefault(false);
            loadBuiltin();
            return;
        }
        fetchTemplate(Number(selected)).then((tpl) => {
            setName(tpl.name);
            setIsDefault(tpl.is_default);
            setContent(tpl.content);
        });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selected, format]);

    const refresh = () =>
        queryClient.invalidateQueries({ queryKey: templatesQueryKey });

    const save = () => {
        setSaving(true);
        setSaveIssues([]);
        const request =
            selected === NEW
                ? createTemplate({ name, format, content, is_default: isDefault })
                : updateTemplate(Number(selected), {
                      name,
                      content,
                      is_default: isDefault,
                  });
        request
            .then((tpl) => {
                toast.success(t("page.subscription-templates.saved", { name: tpl.name }));
                refresh();
                setSelected(String(tpl.id));
            })
            .catch((e) => setSaveIssues(issuesFromError(e)))
            .finally(() => setSaving(false));
    };

    const remove = () => {
        if (selected === NEW) return;
        deleteTemplate(Number(selected)).then(() => {
            toast.success(t("page.subscription-templates.deleted", { name }));
            refresh();
            setSelected(NEW);
        });
    };

    return (
        <SectionWidget
            title={t("page.subscription-templates.title")}
            description={t("page.subscription-templates.description")}
            content={
                <div className="space-y-3">
                    <div className="grid gap-2 sm:grid-cols-2">
                        <select
                            aria-label={t("page.subscription-templates.format")}
                            className={selectStyle}
                            value={format}
                            onChange={(e) => {
                                setFormat(e.target.value as TemplateFormat);
                                setSelected(NEW);
                            }}
                        >
                            {templateFormats.map((f) => (
                                <option key={f} value={f}>
                                    {formatLabel[f]}
                                </option>
                            ))}
                        </select>
                        <select
                            aria-label={t("page.subscription-templates.template")}
                            className={selectStyle}
                            value={selected}
                            onChange={(e) => setSelected(e.target.value)}
                        >
                            <option value={NEW}>
                                {t("page.subscription-templates.new")}
                            </option>
                            {forFormat.map((tpl) => (
                                <option key={tpl.id} value={String(tpl.id)}>
                                    {tpl.name}
                                    {tpl.is_default
                                        ? ` (${t("page.subscription-templates.default")})`
                                        : ""}
                                </option>
                            ))}
                        </select>
                    </div>
                    {!forFormat.some((tpl) => tpl.is_default) && (
                        <p className="text-sm text-muted-foreground">
                            {t("page.subscription-templates.using-builtin")}
                        </p>
                    )}
                    <div className="flex flex-wrap items-center gap-3">
                        <Input
                            className="flex-1 min-w-40"
                            aria-label={t("name")}
                            placeholder={t("name")}
                            maxLength={64}
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                        />
                        <label className="flex items-center gap-2 text-sm">
                            <Switch
                                checked={isDefault}
                                onCheckedChange={setIsDefault}
                            />
                            {t("page.subscription-templates.set-default")}
                        </label>
                    </div>
                    <CodeEditor
                        value={content}
                        language={languageOf(format)}
                        issues={issues}
                        onChange={(v) => {
                            setContent(v);
                            setSaveIssues([]);
                        }}
                    />
                    <IssueList issues={issues} />
                    <div className="flex flex-wrap gap-2">
                        <Button
                            type="button"
                            className="flex-1"
                            disabled={!name.trim() || !lint.valid || lint.checking || saving}
                            onClick={save}
                        >
                            {t("save")}
                        </Button>
                        <Button type="button" variant="outline" onClick={loadBuiltin}>
                            {t("page.subscription-templates.load-builtin")}
                        </Button>
                        {selected !== NEW && (
                            <Button type="button" variant="destructive" onClick={remove}>
                                {t("delete")}
                            </Button>
                        )}
                    </div>
                    <h4 className="font-medium pt-2">
                        {t("page.subscription-templates.preview-title")}
                    </h4>
                    <PreviewPanel
                        draft={lint.valid ? { format, content } : undefined}
                        defaultClient={format}
                    />
                </div>
            }
        />
    );
};
