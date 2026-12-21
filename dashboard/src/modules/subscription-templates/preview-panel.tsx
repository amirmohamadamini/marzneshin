import { useState } from "react";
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

type Props = {
    draft?: { format: TemplateFormat; content: string };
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
    const [result, setResult] = useState<PreviewResult | null>(null);
    const [errors, setErrors] = useState<LintIssue[]>([]);
    const [loading, setLoading] = useState(false);

    const run = () => {
        setLoading(true);
        setErrors([]);
        previewSubscription({
            username: username.trim(),
            client,
            user_agent: client === "auto" ? userAgent : undefined,
            accept: client === "auto" ? accept : undefined,
            draft,
            host,
        })
            .then(setResult)
            .catch((e) => {
                setResult(null);
                setErrors(issuesFromError(e));
            })
            .finally(() => setLoading(false));
    };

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
            <Button
                type="button"
                variant="secondary"
                className="w-full"
                disabled={!username.trim() || loading}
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
