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
    IssueList: () => null,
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
