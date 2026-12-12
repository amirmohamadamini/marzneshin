/*
 * Monaco editor bundled with the dashboard. By default
 * @monaco-editor/react downloads Monaco from the jsDelivr CDN; pointing the
 * loader at the local package keeps every asset on the panel server.
 * This module is lazy-loaded so Monaco is only fetched when an editor opens.
 */
import Editor, { loader } from "@monaco-editor/react";
import type { ComponentProps } from "react";
import { useTheme } from "@marzneshin/features/theme-switch";
// Keep the full editor UI, but register only the node configuration languages.
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
import "monaco-editor/esm/vs/editor/edcore.main";
import "monaco-editor/esm/vs/language/json/monaco.contribution";
import "monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import JsonWorker from "monaco-editor/esm/vs/language/json/json.worker?worker";

self.MonacoEnvironment = {
    getWorker(_workerId: string, label: string) {
        if (label === "json") return new JsonWorker();
        return new EditorWorker();
    },
};

loader.config({ monaco });

const darkTheme = "marzneshin-dark";
// Hex equivalents of the panel's dark colors in globals.css.
const background = "#020817";
const foreground = "#f8fafc";
const muted = "#1e293b";
const mutedForeground = "#94a3b8";

monaco.editor.defineTheme(darkTheme, {
    base: "vs-dark",
    inherit: true,
    rules: [],
    colors: {
        "editor.background": background,
        "editor.foreground": foreground,
        "editor.lineHighlightBackground": muted,
        "editor.lineHighlightBorder": muted,
        "editorLineNumber.foreground": mutedForeground,
        "editorLineNumber.activeForeground": foreground,
        "editorWidget.background": background,
        "editorWidget.border": muted,
        "minimap.background": background,
    },
});

export default function MonacoEditor(props: Omit<ComponentProps<typeof Editor>, "theme">) {
    const { theme } = useTheme();
    const isDark = theme === "dark" ||
        (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);

    return <Editor {...props} theme={isDark ? darkTheme : "vs"} />;
}
