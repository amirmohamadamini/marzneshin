import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@marzneshin/common/components/ui/button";
import { Input } from "@marzneshin/common/components/ui/input";
import {
    type HostDraft,
    issuesFromError,
    type LintIssue,
    previewClients,
    type PreviewClient,
    type PreviewResult,
    previewSubscription,
    type TemplateFormat,
} from "./api";
import { CodeEditor, IssueList } from "./code-editor";

const selectStyle = "block w-full rounded-md border bg-background p-2 text-sm";

const languageFor = (mediaType: string) =>
    mediaType.includes("json")
        ? "json"
        : mediaType.includes("yaml")
          ? "yaml"
          : mediaType.includes("html")
            ? "html"
            : "plaintext";

/** The clients whose output a template of each format builds. */
const clientsOf: Record<TemplateFormat, string[]> = {
    xray: ["xray"],
    "sing-box": ["sing-box"],
    clash: ["clash", "clash-meta"],
};

type Draft = { template_id?: number; format: TemplateFormat; content: string };

type Props = {
    /**
     * A template draft to preview. null means a draft is being edited but
     * its current content has not passed the check yet, so no preview can
     * run; leave it out to preview the saved templates.
     */
    draft?: Draft | null;
    host?: HostDraft;
    defaultClient?: PreviewClient;
};

/** Shows exactly what a user's subscription link returns to a client. */
export const PreviewPanel = ({ draft, host, defaultClient = "auto" }: Props) => {
    const { t } = useTranslation();
    const [username, setUsername] = useState("");
    const [client, setClient] = useState<PreviewClient>(defaultClient);
    const [userAgent, setUserAgent] = useState("");
    const [accept, setAccept] = useState("");
    const [shown, setShown] = useState<{
        input: string;
        result: PreviewResult | null;
        errors: LintIssue[];
    } | null>(null);
    const [loadingFor, setLoadingFor] = useState<string | null>(null);
    const request = useRef(0);

    // A new format starts from its own client.
    useEffect(() => setClient(defaultClient), [defaultClient]);

    const body = {
        username: username.trim(),
        client,
        user_agent: client === "auto" ? userAgent : undefined,
        accept: client === "auto" ? accept : undefined,
        draft: draft ?? undefined,
        host,
    };
    // Output belongs to one stretch of unchanged inputs. Any change to the
    // user, client, headers, host or draft (including an open draft that
    // is not checked yet, kept apart from no draft) ends it: the output,
    // errors and loading state are dropped and every pending answer is
    // ignored, so going back to earlier inputs needs a fresh preview.
    const input = JSON.stringify({ ...body, draft });
    useEffect(() => {
        request.current++;
        setShown(null);
        setLoadingFor(null);
    }, [input]);
    const current = shown?.input === input ? shown : null;
    const result = current?.result ?? null;
    const errors = current?.errors ?? [];
    const loading = loadingFor === input;
    const waiting = draft === null;

    const run = () => {
        if (waiting) return;
        const id = ++request.current;
        const forInput = input;
        setLoadingFor(forInput);
        setShown(null);
        previewSubscription(body)
            .then(
                (value) => ({ input: forInput, result: value, errors: [] }),
                (e) => ({
                    input: forInput,
                    result: null,
                    errors: issuesFromError(e),
                }),
            )
            .then((next) => {
                if (id !== request.current) return;
                setShown(next);
                setLoadingFor(null);
            });
    };

    // Whether the chosen client builds its output from this draft. With
    // User-Agent rules the client is known only from the result.
    const servedClient = client === "auto" ? result?.client : client;
    const ignoresDraft =
        !!draft &&
        servedClient !== undefined &&
        !clientsOf[draft.format].includes(servedClient);

    return (
        <div className="space-y-2">
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                <Input
                    aria-label={t("username")}
                    placeholder={t("username")}
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                />
                <select
                    aria-label={t("page.subscription-templates.client")}
                    className={selectStyle}
                    value={client}
                    onChange={(e) => setClient(e.target.value as PreviewClient)}
                >
                    {previewClients.map((c) => (
                        <option key={c} value={c}>
                            {c === "auto"
                                ? t("page.subscription-templates.by-user-agent")
                                : c}
                        </option>
                    ))}
                </select>
                {client === "auto" && (
                    <>
                        <Input
                            aria-label={t("page.subscription-templates.user-agent")}
                            placeholder={t("page.subscription-templates.user-agent")}
                            value={userAgent}
                            onChange={(e) => setUserAgent(e.target.value)}
                        />
                        <Input
                            aria-label={t("page.subscription-templates.accept")}
                            placeholder={t("page.subscription-templates.accept")}
                            value={accept}
                            onChange={(e) => setAccept(e.target.value)}
                        />
                    </>
                )}
            </div>
            {waiting && (
                <p role="status" className="text-sm text-muted-foreground">
                    {t("page.subscription-templates.preview-needs-check")}
                </p>
            )}
            {ignoresDraft && (
                <p role="status" className="text-sm text-muted-foreground">
                    {t("page.subscription-templates.preview-ignores-draft", {
                        client: servedClient,
                        format: draft.format,
                    })}
                </p>
            )}
            <Button
                type="button"
                variant="secondary"
                className="w-full"
                disabled={!username.trim() || loading || waiting}
                onClick={run}
            >
                {t("page.subscription-templates.preview")}
            </Button>
            <IssueList issues={errors} />
            {result && (
                <div className="space-y-2">
                    <p className="text-sm text-muted-foreground">
                        {t("page.subscription-templates.result", {
                            client: result.client,
                            type: result.media_type,
                        })}
                        {" · "}
                        {t("page.subscription-templates.status", {
                            status: result.status_code,
                        })}
                        {result.matched_rule &&
                            ` · ${t("page.subscription-templates.matched-rule")}: ${result.matched_rule}`}
                        {result.min_version &&
                            ` (${t("page.subscription-templates.from-version", { version: result.min_version })})`}
                        {result.rule_template &&
                            ` · ${t("page.subscription-templates.template")}: ${result.rule_template}`}
                        {result.xray_format &&
                            ` · ${t("page.settings.subscription-settings.xray-format")}: ${t(`page.settings.subscription-settings.xray-${result.xray_format}`)}`}
                    </p>
                    {result.note && <p className="text-sm">{result.note}</p>}
                    {result.body !== null && (
                        <CodeEditor
                            readOnly
                            value={result.body}
                            language={languageFor(result.media_type)}
                        />
                    )}
                </div>
            )}
        </div>
    );
};
