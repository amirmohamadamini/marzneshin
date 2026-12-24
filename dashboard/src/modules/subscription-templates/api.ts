import { useQuery } from "@tanstack/react-query";
import { fetch } from "@marzneshin/common/utils";

export type TemplateFormat = "xray" | "sing-box" | "clash";
export const templateFormats: TemplateFormat[] = ["xray", "sing-box", "clash"];
export const previewClients = [
    "auto",
    "links",
    "base64-links",
    "xray",
    "sing-box",
    "clash",
    "clash-meta",
] as const;
export type PreviewClient = (typeof previewClients)[number];

export type LintIssue = {
    severity: "error" | "warning";
    message: string;
    line: number | null;
    column: number | null;
    path: string | null;
};
export type LintResult = { valid: boolean; issues: LintIssue[] };

export type TemplateSummary = {
    id: number;
    name: string;
    format: TemplateFormat;
    is_default: boolean;
    updated_at: string;
};
export type Template = TemplateSummary & {
    content: string;
    host_ids: number[];
};

export type HostDraft = {
    host_id: number;
    xray_template_id: number | null;
    sing_box_override: Record<string, unknown> | null;
    clash_override: Record<string, unknown> | null;
};

export type PreviewRequest = {
    username: string;
    client: PreviewClient;
    user_agent?: string;
    /** The client's Accept header; text/html can select the HTML page. */
    accept?: string;
    draft?: { template_id?: number; format: TemplateFormat; content: string };
    host?: HostDraft;
};
export type PreviewResult = {
    client: string;
    /** The HTTP status the live link answers with. */
    status_code: number;
    matched_rule: string | null;
    min_version?: string | null;
    /** The template the matched rule chose, when it was used. */
    rule_template?: string | null;
    xray_format?: "classic" | "flat" | null;
    media_type: string;
    headers: Record<string, string>;
    body: string | null;
    note: string | null;
};

export type HostGenerated = {
    xray: string | null;
    sing_box: Record<string, unknown> | null;
    clash: Record<string, unknown> | null;
    clash_meta: Record<string, unknown> | null;
};

const base = "/subscription-templates";
export const templatesQueryKey = ["subscription-templates"];

export const languageOf = (format: TemplateFormat) =>
    format === "clash" ? "yaml" : "json";

export const fetchTemplates = (): Promise<TemplateSummary[]> => fetch(base);
export const fetchTemplate = (id: number): Promise<Template> =>
    fetch(`${base}/${id}`);
export const fetchBuiltin = (
    format: TemplateFormat,
): Promise<{ source: string; content: string }> =>
    fetch(`${base}/builtin/${format}`);
export const createTemplate = (body: {
    name: string;
    format: TemplateFormat;
    content: string;
    is_default: boolean;
}): Promise<Template> => fetch(base, { method: "post", body });
export const updateTemplate = (
    id: number,
    body: { name?: string; content?: string; is_default?: boolean },
): Promise<Template> => fetch(`${base}/${id}`, { method: "put", body });
export const deleteTemplate = (id: number) =>
    fetch(`${base}/${id}`, { method: "delete" });
export const lintTemplate = (
    format: TemplateFormat,
    content: string,
): Promise<LintResult> =>
    fetch(`${base}/lint`, { method: "post", body: { format, content } });
export const lintOverride = (
    format: TemplateFormat,
    override: unknown,
): Promise<LintResult> =>
    fetch(`${base}/lint-override`, {
        method: "post",
        body: { format, override },
    });
export const previewSubscription = (
    body: PreviewRequest,
): Promise<PreviewResult> =>
    fetch(`${base}/preview`, { method: "post", body });
export const fetchHostGenerated = (
    hostId: number,
    username?: string,
): Promise<HostGenerated> =>
    fetch(`${base}/hosts/${hostId}/generated`, {
        query: username ? { username } : undefined,
    });

export const useTemplatesQuery = () =>
    useQuery({
        queryKey: templatesQueryKey,
        queryFn: fetchTemplates,
        initialData: [],
    });

/** The error a 422 from lint-checked endpoints carries, as lint issues. */
export const issuesFromError = (error: any): LintIssue[] => {
    const detail = error?.data?.detail;
    if (detail && Array.isArray(detail.issues) && detail.issues.length)
        return detail.issues;
    const message =
        typeof detail === "string" ? detail : String(error?.message ?? error);
    return [
        { severity: "error", message, line: null, column: null, path: null },
    ];
};
