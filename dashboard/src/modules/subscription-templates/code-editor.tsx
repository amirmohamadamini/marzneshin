import { lazy, Suspense, useEffect, useRef } from "react";
import type { LintIssue } from "./api";

const Editor = lazy(
    () => import("@marzneshin/modules/nodes/dialogs/settings/monaco-editor"),
);

type Props = {
    value: string;
    language: string;
    onChange?: (value: string) => void;
    issues?: LintIssue[];
    readOnly?: boolean;
    height?: string;
};

/**
 * Monaco editor used for templates and host overrides. Syntax errors are
 * marked by Monaco itself; issues from the panel's lint check are added as
 * extra markers so structure problems show on the right line too.
 */
export const CodeEditor = ({
    value,
    language,
    onChange,
    issues = [],
    readOnly,
    height = "40vh",
}: Props) => {
    const editorRef = useRef<any>(null);
    const monacoRef = useRef<any>(null);

    const applyMarkers = () => {
        const editor = editorRef.current;
        const monaco = monacoRef.current;
        const model = editor?.getModel();
        if (!model || !monaco) return;
        monaco.editor.setModelMarkers(
            model,
            "panel-lint",
            issues.map((issue) => {
                const line = Math.min(issue.line ?? 1, model.getLineCount());
                return {
                    severity:
                        issue.severity === "warning"
                            ? monaco.MarkerSeverity.Warning
                            : monaco.MarkerSeverity.Error,
                    message: issue.path
                        ? `${issue.message} (${issue.path})`
                        : issue.message,
                    startLineNumber: line,
                    startColumn: issue.column ?? 1,
                    endLineNumber: line,
                    endColumn: issue.line
                        ? model.getLineMaxColumn(line)
                        : model.getLineMaxColumn(1),
                };
            }),
        );
    };

    // eslint-disable-next-line react-hooks/exhaustive-deps
    useEffect(applyMarkers, [issues]);

    return (
        <Suspense fallback={<div style={{ height }} />}>
            <div dir="ltr" className="text-left">
                <Editor
                    height={height}
                    className="rounded-sm border"
                    language={language}
                    value={value}
                    options={{ readOnly, minimap: { enabled: false } }}
                    onChange={(v) => onChange?.(v ?? "")}
                    onMount={(editor, monaco) => {
                        editorRef.current = editor;
                        monacoRef.current = monaco;
                        applyMarkers();
                    }}
                />
            </div>
        </Suspense>
    );
};

export const IssueList = ({ issues }: { issues: LintIssue[] }) => {
    if (!issues.length) return null;
    return (
        <ul className="text-sm space-y-1" aria-live="polite">
            {issues.map((issue, i) => (
                <li
                    key={i}
                    className={
                        issue.severity === "warning"
                            ? "text-yellow-600 dark:text-yellow-400"
                            : "text-destructive"
                    }
                >
                    {issue.line ? `${issue.line}:${issue.column ?? 1} ` : ""}
                    {issue.path ? `${issue.path}: ` : ""}
                    {issue.message}
                </li>
            ))}
        </ul>
    );
};
