import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "./api";
import { PreviewPanel } from "./preview-panel";

vi.mock("react-i18next", () => ({
    useTranslation: () => ({
        t: (key: string, values?: Record<string, unknown>) =>
            values ? `${key} ${JSON.stringify(values)}` : key,
    }),
}));
vi.mock("./code-editor", () => ({
    CodeEditor: ({ value }: { value: string }) => <pre>{value}</pre>,
    IssueList: ({ issues }: { issues: { message: string }[] }) => (
        <>
            {issues.map((issue, i) => (
                <p key={i}>{issue.message}</p>
            ))}
        </>
    ),
}));
vi.mock("./api", async (original) => ({
    ...(await original<typeof import("./api")>()),
    previewSubscription: vi.fn(),
}));

beforeEach(() => {
    vi.mocked(api.previewSubscription).mockResolvedValue({
        client: "block",
        status_code: 404,
        matched_rule: "^Blocked",
        media_type: "application/json",
        headers: {},
        body: '{"detail":"Not Found"}',
        note: "blocked",
    });
});

describe("PreviewPanel", () => {
    it("sends the Accept header and shows the live status", async () => {
        render(<PreviewPanel />);
        fireEvent.change(screen.getByLabelText("username"), { target: { value: "alice" } });
        fireEvent.change(screen.getByLabelText("page.subscription-templates.user-agent"), {
            target: { value: "Blocked/1" },
        });
        fireEvent.change(screen.getByLabelText("page.subscription-templates.accept"), {
            target: { value: "text/html" },
        });
        await act(async () =>
            fireEvent.click(screen.getByRole("button", { name: "page.subscription-templates.preview" })),
        );
        expect(api.previewSubscription).toHaveBeenCalledWith(
            expect.objectContaining({ user_agent: "Blocked/1", accept: "text/html" }),
        );
        expect(screen.getByText(/"status":404/)).toBeInTheDocument();
    });
});

describe("PreviewPanel with drafts and changing inputs", () => {
    const later = <T,>() => {
        let resolve!: (value: T) => void;
        const promise = new Promise<T>((res) => {
            resolve = res;
        });
        return { promise, resolve };
    };
    const answer = (body: string, client = "xray") => ({
        client,
        status_code: 200,
        matched_rule: null,
        media_type: "application/json",
        headers: {},
        body,
        note: null,
    });
    const previewButton = () =>
        screen.getByRole("button", { name: "page.subscription-templates.preview" });
    const setUser = (value: string) =>
        fireEvent.change(screen.getByLabelText("username"), { target: { value } });
    const clientSelect = () => screen.getByLabelText("page.subscription-templates.client");
    const xray = { format: "xray" as const, content: "{}" };

    it("waits for a checked draft before previewing it", async () => {
        const view = render(<PreviewPanel draft={null} defaultClient="xray" />);
        setUser("alice");
        expect(previewButton()).toBeDisabled();
        expect(
            screen.getByText("page.subscription-templates.preview-needs-check"),
        ).toBeInTheDocument();
        view.rerender(<PreviewPanel draft={xray} defaultClient="xray" />);
        expect(previewButton()).toBeEnabled();
        expect(screen.queryByText("page.subscription-templates.preview-needs-check")).toBeNull();
    });

    it("still previews saved templates and host drafts without a template draft", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("saved"));
        render(<PreviewPanel defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(api.previewSubscription).toHaveBeenLastCalledWith(
            expect.objectContaining({ draft: undefined, client: "xray" }),
        );
        expect(screen.getByText("saved")).toBeInTheDocument();
    });

    it("follows the format when it changes from Xray to Clash", () => {
        const view = render(<PreviewPanel draft={xray} defaultClient="xray" />);
        expect(clientSelect()).toHaveValue("xray");
        view.rerender(
            <PreviewPanel draft={{ format: "clash", content: "a: 1" }} defaultClient="clash" />,
        );
        expect(clientSelect()).toHaveValue("clash");
        expect(screen.queryByText(/preview-ignores-draft/)).toBeNull();
    });

    it("says when the chosen client does not use the draft", () => {
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        fireEvent.change(clientSelect(), { target: { value: "clash" } });
        expect(screen.getByText(/preview-ignores-draft/)).toBeInTheDocument();
    });

    it("drops a late answer for user A after switching to user B", async () => {
        const late = later<api.PreviewResult>();
        vi.mocked(api.previewSubscription).mockReturnValueOnce(late.promise);
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        fireEvent.click(previewButton());
        setUser("bob");
        // B can be previewed at once; A's answer is not shown for B.
        expect(previewButton()).toBeEnabled();
        await act(async () => late.resolve(answer("for alice")));
        expect(screen.queryByText("for alice")).toBeNull();
    });

    it("clears the output when the user, client, headers or draft change", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("output"));
        const view = render(<PreviewPanel draft={xray} defaultClient="auto" />);
        const show = async () => {
            await act(async () => fireEvent.click(previewButton()));
            expect(screen.getByText("output")).toBeInTheDocument();
        };
        setUser("alice");
        for (const change of [
            () => setUser("bob"),
            () =>
                fireEvent.change(screen.getByLabelText("page.subscription-templates.user-agent"), {
                    target: { value: "v2rayN" },
                }),
            () =>
                fireEvent.change(screen.getByLabelText("page.subscription-templates.accept"), {
                    target: { value: "text/html" },
                }),
            () =>
                view.rerender(
                    <PreviewPanel draft={{ ...xray, content: "{ }" }} defaultClient="auto" />,
                ),
            () => fireEvent.change(clientSelect(), { target: { value: "links" } }),
        ]) {
            await show();
            change();
            expect(screen.queryByText("output")).toBeNull();
        }
    });

    it("clears the output when the host draft changes", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("host output"));
        const host = { host_id: 1, xray_template_id: null, sing_box_override: null, clash_override: null };
        const view = render(<PreviewPanel host={host} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(screen.getByText("host output")).toBeInTheDocument();
        view.rerender(<PreviewPanel host={{ ...host, xray_template_id: 3 }} defaultClient="xray" />);
        expect(screen.queryByText("host output")).toBeNull();
    });
});

describe("PreviewPanel never shows output from an earlier editing session", () => {
    beforeEach(() => {
        vi.mocked(api.previewSubscription).mockClear();
    });
    const later = <T,>() => {
        let resolve!: (value: T) => void;
        let reject!: (error: unknown) => void;
        const promise = new Promise<T>((res, rej) => {
            resolve = res;
            reject = rej;
        });
        return { promise, resolve, reject };
    };
    const answer = (body: string, client = "xray") => ({
        client,
        status_code: 200,
        matched_rule: null,
        media_type: "application/json",
        headers: {},
        body,
        note: null,
    });
    const previewButton = () =>
        screen.getByRole("button", { name: "page.subscription-templates.preview" });
    const setUser = (value: string) =>
        fireEvent.change(screen.getByLabelText("username"), { target: { value } });
    const clientSelect = () => screen.getByLabelText("page.subscription-templates.client");
    const xray = { format: "xray" as const, content: "{}" };
    const host = { host_id: 1, xray_template_id: null, sing_box_override: null, clash_override: null };
    /** Queue answers the test resolves by hand, in any order. */
    const queue = () => {
        const calls: ReturnType<typeof later<api.PreviewResult>>[] = [];
        vi.mocked(api.previewSubscription).mockImplementation(() => {
            const d = later<api.PreviewResult>();
            calls.push(d);
            return d.promise;
        });
        return calls;
    };

    it("does not restore a finished preview after A -> B -> A", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("for alice"));
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(screen.getByText("for alice")).toBeInTheDocument();
        setUser("bob");
        setUser("alice");
        expect(screen.queryByText("for alice")).toBeNull();
        expect(previewButton()).toBeEnabled();
    });

    it("ignores a late answer after A -> B -> A, and its loading state", async () => {
        const calls = queue();
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        fireEvent.click(previewButton());
        expect(previewButton()).toBeDisabled();
        setUser("bob");
        setUser("alice");
        // The old request no longer holds the button for these inputs.
        expect(previewButton()).toBeEnabled();
        await act(async () => calls[0].resolve(answer("old alice")));
        expect(screen.queryByText("old alice")).toBeNull();
        expect(previewButton()).toBeEnabled();
    });

    it("keeps a newer answer when an older request finishes last", async () => {
        const calls = queue();
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        fireEvent.click(previewButton());
        setUser("bob");
        fireEvent.click(previewButton());
        await act(async () => calls[1].resolve(answer("for bob")));
        await act(async () => calls[0].resolve(answer("for alice")));
        expect(screen.getByText("for bob")).toBeInTheDocument();
        expect(screen.queryByText("for alice")).toBeNull();
    });

    it("lets only the newest request for identical inputs finish loading", async () => {
        const calls = queue();
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        fireEvent.click(previewButton());
        setUser("bob");
        setUser("alice");
        fireEvent.click(previewButton());
        // The first request ends first: the second is still loading.
        await act(async () => calls[0].resolve(answer("first")));
        expect(screen.queryByText("first")).toBeNull();
        expect(previewButton()).toBeDisabled();
        await act(async () => calls[1].resolve(answer("second")));
        expect(screen.getByText("second")).toBeInTheDocument();
        expect(previewButton()).toBeEnabled();
    });

    it("drops errors and loading from requests for earlier inputs", async () => {
        const calls = queue();
        render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        fireEvent.click(previewButton());
        setUser("bob");
        fireEvent.click(previewButton());
        expect(previewButton()).toBeDisabled();
        await act(async () => calls[0].reject(new Error("alice failed")));
        expect(screen.queryByText("alice failed")).toBeNull();
        // Bob's request is still the one loading.
        expect(previewButton()).toBeDisabled();
        await act(async () => calls[1].reject(new Error("bob failed")));
        expect(screen.getByText("bob failed")).toBeInTheDocument();
        setUser("carol");
        setUser("bob");
        expect(screen.queryByText("bob failed")).toBeNull();
    });

    it("clears a saved preview as soon as an unchecked draft opens", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("saved"));
        const view = render(<PreviewPanel defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(screen.getByText("saved")).toBeInTheDocument();
        view.rerender(<PreviewPanel draft={null} defaultClient="xray" />);
        expect(screen.queryByText("saved")).toBeNull();
        expect(previewButton()).toBeDisabled();
        // Once the draft passes, the saved output does not come back.
        view.rerender(<PreviewPanel draft={xray} defaultClient="xray" />);
        expect(screen.queryByText("saved")).toBeNull();
    });

    it("never shows a pending saved preview while the draft is checked", async () => {
        const calls = queue();
        const view = render(<PreviewPanel defaultClient="xray" />);
        setUser("alice");
        fireEvent.click(previewButton());
        view.rerender(<PreviewPanel draft={null} defaultClient="xray" />);
        await act(async () => calls[0].resolve(answer("saved")));
        expect(screen.queryByText("saved")).toBeNull();
        view.rerender(<PreviewPanel draft={xray} defaultClient="xray" />);
        expect(screen.queryByText("saved")).toBeNull();
        expect(previewButton()).toBeEnabled();
        // Back to no draft: the late saved answer still does not appear.
        view.rerender(<PreviewPanel defaultClient="xray" />);
        expect(screen.queryByText("saved")).toBeNull();
        expect(api.previewSubscription).toHaveBeenCalledTimes(1);
    });

    it("needs a fresh preview after the draft fails and passes the check again", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("draft output"));
        const view = render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(screen.getByText("draft output")).toBeInTheDocument();
        view.rerender(<PreviewPanel draft={null} defaultClient="xray" />);
        expect(screen.queryByText("draft output")).toBeNull();
        view.rerender(<PreviewPanel draft={{ ...xray }} defaultClient="xray" />);
        expect(screen.queryByText("draft output")).toBeNull();
        await act(async () => fireEvent.click(previewButton()));
        expect(api.previewSubscription).toHaveBeenCalledTimes(2);
        expect(api.previewSubscription).toHaveBeenLastCalledWith(
            expect.objectContaining({ draft: xray }),
        );
    });

    it("never sends a draft that has not passed the check", async () => {
        render(<PreviewPanel draft={null} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(api.previewSubscription).not.toHaveBeenCalled();
    });

    it("clears output and picks the format's client when the format changes", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("xray output"));
        const clash = { format: "clash" as const, content: "a: 1" };
        const view = render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(screen.getByText("xray output")).toBeInTheDocument();
        view.rerender(<PreviewPanel draft={clash} defaultClient="clash" />);
        expect(clientSelect()).toHaveValue("clash");
        expect(screen.queryByText("xray output")).toBeNull();
        view.rerender(<PreviewPanel draft={xray} defaultClient="xray" />);
        expect(clientSelect()).toHaveValue("xray");
        expect(screen.queryByText("xray output")).toBeNull();
    });

    it("covers User-Agent, Accept and host changes with A -> B -> A", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("output"));
        const view = render(<PreviewPanel host={host} defaultClient="auto" />);
        setUser("alice");
        const userAgent = () => screen.getByLabelText("page.subscription-templates.user-agent");
        const accept = () => screen.getByLabelText("page.subscription-templates.accept");
        for (const [change, undo] of [
            [
                () => fireEvent.change(userAgent(), { target: { value: "v2rayN" } }),
                () => fireEvent.change(userAgent(), { target: { value: "" } }),
            ],
            [
                () => fireEvent.change(accept(), { target: { value: "text/html" } }),
                () => fireEvent.change(accept(), { target: { value: "" } }),
            ],
            [
                () => fireEvent.change(clientSelect(), { target: { value: "links" } }),
                () => fireEvent.change(clientSelect(), { target: { value: "auto" } }),
            ],
            [
                () => view.rerender(<PreviewPanel host={{ ...host, xray_template_id: 3 }} defaultClient="auto" />),
                () => view.rerender(<PreviewPanel host={host} defaultClient="auto" />),
            ],
        ]) {
            await act(async () => fireEvent.click(previewButton()));
            expect(screen.getByText("output")).toBeInTheDocument();
            change();
            undo();
            expect(screen.queryByText("output")).toBeNull();
        }
    });

    it("keeps a valid preview through unrelated rerenders", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("host output"));
        const view = render(<PreviewPanel host={host} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        expect(screen.getByText("host output")).toBeInTheDocument();
        // Equal props in new objects are the same inputs.
        view.rerender(<PreviewPanel host={{ ...host }} defaultClient="xray" />);
        view.rerender(<PreviewPanel host={{ ...host }} defaultClient="xray" />);
        expect(screen.getByText("host output")).toBeInTheDocument();
        expect(api.previewSubscription).toHaveBeenCalledTimes(1);
    });

    it("keeps a draft preview through rerenders with an equal draft", async () => {
        vi.mocked(api.previewSubscription).mockResolvedValue(answer("draft output"));
        const view = render(<PreviewPanel draft={xray} defaultClient="xray" />);
        setUser("alice");
        await act(async () => fireEvent.click(previewButton()));
        view.rerender(<PreviewPanel draft={{ ...xray }} defaultClient="xray" />);
        expect(screen.getByText("draft output")).toBeInTheDocument();
        expect(api.previewSubscription).toHaveBeenCalledTimes(1);
    });
});
