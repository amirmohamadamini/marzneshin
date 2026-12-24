import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";
import * as api from "./api";
import { SubscriptionTemplatesWidget } from "./templates-widget";

vi.mock("react-i18next", () => ({
    useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@tanstack/react-query", async (original) => ({
    ...(await original<typeof import("@tanstack/react-query")>()),
    useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));
vi.mock("@marzneshin/common/components", () => ({
    SectionWidget: ({ content }: { content: React.ReactNode }) => <div>{content}</div>,
}));
const previewProps = vi.hoisted(() => ({ last: undefined as any }));
vi.mock("./preview-panel", () => ({
    PreviewPanel: (props: unknown) => {
        previewProps.last = props;
        return null;
    },
}));
vi.mock("./code-editor", () => ({
    CodeEditor: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
        <textarea aria-label="editor" value={value} onChange={(e) => onChange(e.target.value)} />
    ),
    IssueList: ({ issues }: { issues: { message: string }[] }) => (
        <ul aria-label="issues">
            {issues.map((issue, i) => (
                <li key={i}>{issue.message}</li>
            ))}
        </ul>
    ),
}));
vi.mock("./api", async (original) => ({
    ...(await original<typeof import("./api")>()),
    useTemplatesQuery: () => ({
        data: [
            { id: 1, name: "A", format: "xray", is_default: false },
            { id: 2, name: "B", format: "xray", is_default: false },
            // Listed so the select can show it once created.
            { id: 9, name: "N", format: "xray", is_default: false },
        ],
    }),
    fetchTemplate: vi.fn(),
    fetchBuiltin: vi.fn(),
    lintTemplate: vi.fn(),
    updateTemplate: vi.fn(),
    createTemplate: vi.fn(),
    deleteTemplate: vi.fn(),
}));

const later = <T,>() => {
    let resolve!: (value: T) => void;
    let reject!: (error: unknown) => void;
    const promise = new Promise<T>((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
};

let pending: Record<number, ReturnType<typeof later<any>>[]>;
let lint: ReturnType<typeof later<api.LintResult>>[];

beforeEach(() => {
    vi.clearAllMocks();
    pending = {};
    lint = [];
    answered = 0;
    vi.mocked(api.fetchBuiltin).mockResolvedValue({ source: "builtin", content: "builtin" });
    vi.mocked(api.fetchTemplate).mockImplementation((id) => {
        const d = later<any>();
        (pending[id] ??= []).push(d);
        return d.promise;
    });
    vi.mocked(api.lintTemplate).mockImplementation(() => {
        const d = later<api.LintResult>();
        lint.push(d);
        return d.promise;
    });
    vi.mocked(api.updateTemplate).mockImplementation(async (id) => ({
        id, name: "x", format: "xray", is_default: false, content: "",
    }) as any);
});

const tpl = (id: number) => ({
    id, name: id === 1 ? "A" : "B", format: "xray", is_default: false, content: `content ${id}`,
});
const select = (value: string) =>
    fireEvent.change(screen.getByLabelText("page.subscription-templates.template"), {
        target: { value },
    });
const save = () => screen.getByRole("button", { name: "save" });
let answered = 0;
/** Wait for the next lint request and let it pass. */
const passLint = async () => {
    await waitFor(() => expect(lint.length).toBeGreaterThan(answered), { timeout: 2000 });
    answered = lint.length;
    await act(async () => lint[lint.length - 1].resolve({ valid: true, issues: [] }));
};

describe("SubscriptionTemplatesWidget", () => {
    it("never sends A's content as B while B is still loading", async () => {
        render(<SubscriptionTemplatesWidget />);
        select("1");
        await act(async () => pending[1][0].resolve(tpl(1)));
        await passLint();
        expect(save()).toBeEnabled();
        select("2");
        // B has not arrived: nothing from A may be saved as B.
        expect(save()).toBeDisabled();
        fireEvent.click(save());
        expect(api.updateTemplate).not.toHaveBeenCalled();
        await act(async () => pending[2][0].resolve(tpl(2)));
        expect(screen.getByLabelText("editor")).toHaveValue("content 2");
        expect(save()).toBeDisabled(); // B's content has not passed lint yet
        await passLint();
        fireEvent.click(save());
        await waitFor(() => expect(api.updateTemplate).toHaveBeenCalledTimes(1));
        // Nothing was edited in B, and nothing from A is sent.
        expect(api.updateTemplate).toHaveBeenCalledWith(2, {});
    });

    it("keeps save disabled until edited content passes lint", async () => {
        render(<SubscriptionTemplatesWidget />);
        select("1");
        await act(async () => pending[1][0].resolve(tpl(1)));
        await passLint();
        fireEvent.change(screen.getByLabelText("editor"), { target: { value: "edited" } });
        expect(save()).toBeDisabled();
        await passLint();
        expect(save()).toBeEnabled();
    });

    it("shows a failed load with a retry", async () => {
        render(<SubscriptionTemplatesWidget />);
        select("1");
        await act(async () => pending[1][0].reject(new Error("offline")));
        expect(screen.getByText("page.subscription-templates.load-failed")).toBeInTheDocument();
        expect(save()).toBeDisabled();
        fireEvent.click(screen.getByRole("button", { name: "page.subscription-templates.retry" }));
        await act(async () => pending[1][1].resolve(tpl(1)));
        expect(screen.getByLabelText("editor")).toHaveValue("content 1");
    });
});

describe("SubscriptionTemplatesWidget after review", () => {
    const loadA = async () => {
        select("1");
        await act(async () => pending[1][0].resolve(tpl(1)));
        await passLint();
    };

    it("does not show A's old draft when going A to B and back to A", async () => {
        render(<SubscriptionTemplatesWidget />);
        await loadA();
        fireEvent.change(screen.getByLabelText("editor"), { target: { value: "edited A" } });
        select("2");
        select("1");
        expect(screen.queryByLabelText("editor")).toBeNull();
        expect(save()).toBeDisabled();
        await act(async () => pending[1][1].resolve(tpl(1)));
        expect(screen.getByLabelText("editor")).toHaveValue("content 1");
    });

    it("keeps the current selection when an earlier save finishes late", async () => {
        const saved = later<any>();
        vi.mocked(api.updateTemplate).mockReturnValue(saved.promise);
        render(<SubscriptionTemplatesWidget />);
        await loadA();
        fireEvent.click(save());
        select("2");
        await act(async () => pending[2][0].resolve(tpl(2)));
        await act(async () =>
            saved.resolve({ id: 1, name: "A", format: "xray", is_default: false, content: "" }),
        );
        expect(screen.getByLabelText("page.subscription-templates.template")).toHaveValue("2");
        expect(screen.getByLabelText("editor")).toHaveValue("content 2");
    });

    it("keeps the current selection when an earlier delete finishes late", async () => {
        const removed = later<any>();
        vi.mocked(api.deleteTemplate).mockReturnValue(removed.promise);
        render(<SubscriptionTemplatesWidget />);
        await loadA();
        fireEvent.click(screen.getByRole("button", { name: "delete" }));
        expect(screen.getByRole("button", { name: "delete" })).toBeDisabled();
        select("2");
        await act(async () => removed.resolve({}));
        expect(screen.getByLabelText("page.subscription-templates.template")).toHaveValue("2");
    });

    it("sends one save for two clicks in the same tick", async () => {
        render(<SubscriptionTemplatesWidget />);
        await loadA();
        act(() => {
            save().click();
            save().click();
        });
        await waitFor(() => expect(api.updateTemplate).toHaveBeenCalled());
        expect(api.updateTemplate).toHaveBeenCalledTimes(1);
    });

    it("says when lint could not run and lets the user retry", async () => {
        render(<SubscriptionTemplatesWidget />);
        select("1");
        await act(async () => pending[1][0].resolve(tpl(1)));
        await waitFor(() => expect(lint.length).toBe(1), { timeout: 2000 });
        await act(async () => lint[0].reject(new Error("offline")));
        expect(save()).toBeDisabled();
        fireEvent.click(screen.getByRole("button", { name: "page.subscription-templates.lint-retry" }));
        answered = 1;
        await passLint();
        expect(save()).toBeEnabled();
    });
});

describe("SubscriptionTemplatesWidget create and visits", () => {
    const editor = () => screen.getByLabelText("editor");
    const templateSelect = () =>
        screen.getByLabelText("page.subscription-templates.template");
    const type = (value: string) => fireEvent.change(editor(), { target: { value } });
    const created = (content: string) =>
        ({ id: 9, name: "N", format: "xray", is_default: false, content, host_ids: [] }) as any;

    /** Open New with the built-in loaded, named and passing lint. */
    const openNew = async () => {
        render(<SubscriptionTemplatesWidget />);
        await waitFor(() => expect(editor()).toHaveValue("builtin"));
        fireEvent.change(screen.getByLabelText("name"), { target: { value: "N" } });
        await passLint();
        expect(save()).toBeEnabled();
    };

    it("keeps typing done after submit on the created template", async () => {
        const post = later<any>();
        vi.mocked(api.createTemplate).mockReturnValue(post.promise);
        await openNew();
        fireEvent.click(save());
        type("typed after submit");
        await act(async () => post.resolve(created("builtin")));
        expect(templateSelect()).toHaveValue("9");
        expect(editor()).toHaveValue("typed after submit");
        // The created template is not loaded again over the newer edit.
        expect(api.fetchTemplate).not.toHaveBeenCalled();
        await passLint();
        fireEvent.click(save());
        await waitFor(() => expect(api.updateTemplate).toHaveBeenCalledTimes(1));
        expect(api.updateTemplate).toHaveBeenCalledWith(9, { content: "typed after submit" });
    });

    it("does not take over a later visit to New (New, B, New)", async () => {
        const post = later<any>();
        vi.mocked(api.createTemplate).mockReturnValue(post.promise);
        await openNew();
        fireEvent.click(save());
        select("2");
        select("new");
        await waitFor(() => expect(editor()).toHaveValue("builtin"));
        type("a second new one");
        await act(async () => post.resolve(created("builtin")));
        expect(templateSelect()).toHaveValue("new");
        expect(editor()).toHaveValue("a second new one");
        expect(toast.success).toHaveBeenCalled();
    });

    it("shows a failed create of an earlier visit as a toast only", async () => {
        const post = later<any>();
        vi.mocked(api.createTemplate).mockReturnValue(post.promise);
        await openNew();
        fireEvent.click(save());
        select("2");
        select("new");
        await waitFor(() => expect(editor()).toHaveValue("builtin"));
        await act(async () => post.reject(new Error("name taken")));
        expect(screen.queryByText("name taken")).toBeNull();
        expect(toast.error).toHaveBeenCalledWith("name taken");
    });

    it("shows a failed save in the same visit next to the editor", async () => {
        vi.mocked(api.createTemplate).mockRejectedValue(new Error("name taken"));
        await openNew();
        fireEvent.click(save());
        expect(await screen.findByText("name taken")).toBeInTheDocument();
        expect(toast.error).not.toHaveBeenCalled();
    });

    it("applies a built-in load that finishes after the create", async () => {
        const post = later<any>();
        const builtin = later<any>();
        vi.mocked(api.createTemplate).mockReturnValue(post.promise);
        await openNew();
        vi.mocked(api.fetchBuiltin).mockReturnValueOnce(builtin.promise);
        type("custom");
        await passLint();
        fireEvent.click(screen.getByRole("button", { name: "page.subscription-templates.load-builtin" }));
        fireEvent.click(save());
        await act(async () => post.resolve(created("custom")));
        expect(templateSelect()).toHaveValue("9");
        await act(async () => builtin.resolve({ source: "builtin", content: "builtin again" }));
        expect(editor()).toHaveValue("builtin again");
        await passLint();
        fireEvent.click(save());
        await waitFor(() => expect(api.updateTemplate).toHaveBeenCalledTimes(1));
        expect(api.updateTemplate).toHaveBeenCalledWith(9, { content: "builtin again" });
    });

    it("keeps a later visit to the same template after a late save error", async () => {
        const put = later<any>();
        vi.mocked(api.updateTemplate).mockReturnValue(put.promise);
        render(<SubscriptionTemplatesWidget />);
        select("1");
        await act(async () => pending[1][0].resolve(tpl(1)));
        await passLint();
        fireEvent.click(save());
        select("2");
        select("1");
        await act(async () => pending[1][1].resolve(tpl(1)));
        await act(async () => put.reject(new Error("conflict")));
        expect(screen.queryByText("conflict")).toBeNull();
        expect(toast.error).toHaveBeenCalledWith("conflict");
        expect(templateSelect()).toHaveValue("1");
    });

    it("keeps a later visit to the same template after a late delete", async () => {
        const removed = later<any>();
        vi.mocked(api.deleteTemplate).mockReturnValue(removed.promise);
        render(<SubscriptionTemplatesWidget />);
        select("1");
        await act(async () => pending[1][0].resolve(tpl(1)));
        fireEvent.click(screen.getByRole("button", { name: "delete" }));
        select("2");
        select("1");
        await act(async () => pending[1][1].resolve(tpl(1)));
        await act(async () => removed.resolve({}));
        expect(templateSelect()).toHaveValue("1");
        expect(editor()).toHaveValue("content 1");
    });
});

describe("SubscriptionTemplatesWidget preview", () => {
    it("previews a draft only once its current content passed lint", async () => {
        render(<SubscriptionTemplatesWidget />);
        select("1");
        // Still loading: the open template has no checked content yet, so
        // the saved templates are not previewed in its place.
        expect(previewProps.last.draft).toBeNull();
        await act(async () => pending[1][0].resolve(tpl(1)));
        // Lint pending: a draft exists but is not checked.
        expect(previewProps.last.draft).toBeNull();
        await passLint();
        expect(previewProps.last.draft).toEqual({
            format: "xray",
            content: "content 1",
            template_id: 1,
        });
        // An edit waits for its own check; a failed check keeps it blocked.
        fireEvent.change(screen.getByLabelText("editor"), { target: { value: "edited" } });
        expect(previewProps.last.draft).toBeNull();
        await waitFor(() => expect(lint.length).toBe(2), { timeout: 2000 });
        await act(async () => lint[1].reject(new Error("offline")));
        expect(previewProps.last.draft).toBeNull();
    });

    it("blocks the preview on start and when a template fails to load", async () => {
        render(<SubscriptionTemplatesWidget />);
        // The built-in for New is loading: no saved-template preview.
        expect(previewProps.last.draft).toBeNull();
        await waitFor(() => expect(screen.getByLabelText("editor")).toHaveValue("builtin"));
        select("1");
        await act(async () => pending[1][0].reject(new Error("offline")));
        expect(screen.getByText("page.subscription-templates.load-failed")).toBeInTheDocument();
        expect(previewProps.last.draft).toBeNull();
    });

    it("hands the new format to the preview when switching Xray to Clash", async () => {
        render(<SubscriptionTemplatesWidget />);
        expect(previewProps.last.defaultClient).toBe("xray");
        fireEvent.change(screen.getByLabelText("page.subscription-templates.format"), {
            target: { value: "clash" },
        });
        expect(previewProps.last.defaultClient).toBe("clash");
        expect(previewProps.last.draft?.format).not.toBe("xray");
        // The Clash built-in loads and waits for its own check.
        await waitFor(() => expect(screen.getByLabelText("editor")).toHaveValue("builtin"));
        expect(previewProps.last.draft).toBeNull();
    });
});
