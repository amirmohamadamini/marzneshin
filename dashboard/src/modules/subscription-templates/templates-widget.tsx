import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { SectionWidget } from "@marzneshin/common/components";
import { Button } from "@marzneshin/common/components/ui/button";
import { Input } from "@marzneshin/common/components/ui/input";
import { Switch } from "@marzneshin/common/components/ui/switch";
import {
    deleteTemplate,
    issuesFromError,
    languageOf,
    type LintIssue,
    lintTemplate,
    type TemplateFormat,
    templateFormats,
    templatesQueryKey,
    useTemplatesQuery,
} from "./api";
import { CodeEditor, IssueList } from "./code-editor";
import { PreviewPanel } from "./preview-panel";
import { useDebouncedLint } from "./use-lint";
import { NEW, useTemplateDraft } from "./use-template-draft";

const selectStyle = "block w-full rounded-md border bg-background p-2 text-sm";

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
    const [selected, setSelectedState] = useState<string>(NEW);
    const [saveIssues, setSaveIssues] = useState<LintIssue[]>([]);
    const [saving, setSaving] = useState(false);
    const [deleting, setDeleting] = useState(false);
    const busy = useRef(false);
    const editor = useTemplateDraft(format, selected);
    const { draft } = editor;
    const name = draft?.name ?? "";
    const content = draft?.content ?? "";

    const setSelected = (value: string) => {
        setSaveIssues([]);
        setSelectedState(value);
    };
    // Lint only content that belongs to the current selection, and allow
    // saving only once that exact content passed.
    const lint = useDebouncedLint(
        { format, content },
        (i) => lintTemplate(i.format, i.content),
        draft !== null && content.trim().length > 0,
    );
    const issues = saveIssues.length ? saveIssues : lint.issues;
    const forFormat = templates.filter((tpl) => tpl.format === format);

    const loadBuiltin = () =>
        editor.loadBuiltin().then((ok) => {
            if (!ok) toast.error(t("page.subscription-templates.load-failed"));
        });

    const refresh = () =>
        queryClient.invalidateQueries({ queryKey: templatesQueryKey });

    const save = () => {
        if (busy.current) return;
        const saving = editor.save();
        if (!saving) return;
        busy.current = true;
        setSaving(true);
        setSaveIssues([]);
        // A late save acts only on the visit it started from: not on
        // another selection, nor on a later visit to the same one.
        saving.request
            .then((tpl) => {
                toast.success(t("page.subscription-templates.saved", { name: tpl.name }));
                refresh();
                // A create keeps the open draft on its new ID.
                if (saving.settle(tpl)) setSelected(String(tpl.id));
            })
            .catch((e) => {
                const issues = issuesFromError(e);
                if (saving.isCurrent()) setSaveIssues(issues);
                else toast.error(issues[0].message);
            })
            .finally(() => {
                busy.current = false;
                setSaving(false);
            });
    };

    const remove = () => {
        if (selected === NEW || deleting) return;
        const isCurrent = editor.stamp();
        setDeleting(true);
        deleteTemplate(Number(selected))
            .then(() => {
                toast.success(t("page.subscription-templates.deleted", { name }));
                refresh();
                // Rules that used it went back to the usual template.
                queryClient.invalidateQueries({
                    queryKey: ["system", "settings", "subscription"],
                });
                if (isCurrent()) setSelected(NEW);
            })
            .catch((e) => toast.error(issuesFromError(e)[0].message))
            .finally(() => setDeleting(false));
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
                            disabled={!draft}
                            onChange={(e) => editor.edit({ name: e.target.value })}
                        />
                        <label className="flex items-center gap-2 text-sm">
                            <Switch
                                checked={draft?.isDefault ?? false}
                                disabled={!draft}
                                onCheckedChange={(isDefault) =>
                                    editor.edit({ isDefault })
                                }
                            />
                            {t("page.subscription-templates.set-default")}
                        </label>
                    </div>
                    {editor.failed && (
                        <div
                            role="alert"
                            className="flex items-center gap-3 rounded-md border border-destructive p-2 text-sm"
                        >
                            <span className="flex-1">
                                {t("page.subscription-templates.load-failed")}
                            </span>
                            <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                onClick={editor.retry}
                            >
                                {t("page.subscription-templates.retry")}
                            </Button>
                        </div>
                    )}
                    {editor.loading && (
                        <p role="status" className="text-sm text-muted-foreground">
                            {t("page.subscription-templates.loading")}
                        </p>
                    )}
                    {draft && (
                        <CodeEditor
                            value={content}
                            language={languageOf(format)}
                            issues={issues}
                            onChange={(v) => {
                                editor.edit({ content: v });
                                setSaveIssues([]);
                            }}
                        />
                    )}
                    <IssueList issues={issues} />
                    {lint.failed && (
                        <div
                            role="alert"
                            className="flex flex-wrap items-center gap-3 text-sm"
                        >
                            <span className="flex-1">
                                {t("page.subscription-templates.lint-failed")}
                            </span>
                            <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                onClick={lint.retry}
                            >
                                {t("page.subscription-templates.lint-retry")}
                            </Button>
                        </div>
                    )}
                    <div className="flex flex-wrap gap-2">
                        <Button
                            type="button"
                            className="flex-1"
                            disabled={
                                !draft || !name.trim() || !lint.passed || saving
                            }
                            onClick={save}
                        >
                            {t("save")}
                        </Button>
                        <Button
                            type="button"
                            variant="outline"
                            disabled={!draft}
                            onClick={loadBuiltin}
                        >
                            {t("page.subscription-templates.load-builtin")}
                        </Button>
                        {selected !== NEW && (
                            <Button
                                type="button"
                                variant="destructive"
                                disabled={deleting}
                                onClick={remove}
                            >
                                {t("delete")}
                            </Button>
                        )}
                    </div>
                    <h4 className="font-medium pt-2">
                        {t("page.subscription-templates.preview-title")}
                    </h4>
                    <PreviewPanel
                        draft={
                            // A template is always open here: preview it
                            // only once its current content passed the
                            // check. While it loads, or if it failed to
                            // load, block the preview instead of showing
                            // the saved templates in its place.
                            draft && lint.passed
                                ? {
                                      format,
                                      content,
                                      ...(selected !== NEW && {
                                          template_id: Number(selected),
                                      }),
                                  }
                                : null
                        }
                        defaultClient={format}
                    />
                </div>
            }
        />
    );
};
