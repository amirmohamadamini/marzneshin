import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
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
vi.mock("./preview-panel", () => ({ PreviewPanel: () => null }));
vi.mock("./code-editor", () => ({
    CodeEditor: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
        <textarea aria-label="editor" value={value} onChange={(e) => onChange(e.target.value)} />
    ),
    IssueList: () => null,
}));
vi.mock("./api", async (original) => ({
    ...(await original<typeof import("./api")>()),
    useTemplatesQuery: () => ({
        data: [
            { id: 1, name: "A", format: "xray", is_default: false },
            { id: 2, name: "B", format: "xray", is_default: false },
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
        expect(api.updateTemplate).toHaveBeenCalledWith(2, {
            name: "B", content: "content 2", is_default: false,
        });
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
