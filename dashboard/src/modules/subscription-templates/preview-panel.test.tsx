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
