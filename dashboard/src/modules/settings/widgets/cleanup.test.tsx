import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { expect, it, vi } from "vitest";
import { fetch } from "@marzneshin/common/utils";
import en from "../../../../public/locales/en.json";
import fa from "../../../../public/locales/fa.json";
import { CleanupWidget, cleanupCsv } from "./cleanup";

vi.mock("@marzneshin/common/utils", async original => ({
    ...await original<typeof import("@marzneshin/common/utils")>(), fetch: vi.fn(),
}));
vi.mock("@marzneshin/modules/admins/api/admins.query", () => ({
    useAdminsQuery: ({ filters }: { filters: { username: string } }) => ({
        data: { pageCount: 2, entities: filters.username ? [] : [{ id: 8, username: "Ava" }] },
    }),
}));
vi.mock("@marzneshin/modules/services/api/services.query", () => ({
    useServicesQuery: () => ({ data: { entities: [{ id: 9, name: "Plus" }] } }),
}));

const item = { id: 2, username: "sam", admin_username: "Ava", status: "expired", since: null };
const preview = { items: [item, { ...item, id: 3, username: "bob", status: "active" }], excluded: 1, active: 1,
    token: `${Math.floor(Date.now() / 1000)}.abcdef` };
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (text: string) => fireEvent.click(screen.getByText(text));

async function setup(lng = "en") {
    vi.mocked(fetch).mockReset().mockResolvedValue(preview);
    const i18n = createInstance();
    await i18n.init({ lng, resources: { en: { translation: en }, fa: { translation: fa } } });
    render(<QueryClientProvider client={new QueryClient()}>
        <I18nextProvider i18n={i18n}><CleanupWidget /></I18nextProvider>
    </QueryClientProvider>);
}

it("limits all statuses to one owner and submits only explicitly confirmed rows", async () => {
    await setup();
    change("Status", "all");
    expect(screen.getByText("Preview users").hasAttribute("disabled")).toBe(true);
    change("Admin", "8");
    change("Service", "9");
    click("Preview users");
    const box = await screen.findByLabelText("sam") as HTMLInputElement;
    expect(box.checked).toBe(false);
    const filters = { status: "all", months: null, admin_id: 8, service_id: 9 };
    expect(fetch).toHaveBeenCalledWith("/cleanup/preview", { method: "post", retry: 0, body: filters });
    fireEvent.click(box);
    fireEvent.click(screen.getByLabelText(en.cleanup.warning));
    change("Type 1 to confirm the number of users", "۱");
    change("Type the admin username Ava", "ava");
    click("Delete selected users");
    expect(fetch).toHaveBeenCalledOnce();
    change("Type the admin username Ava", "Ava");
    vi.mocked(fetch).mockResolvedValueOnce({ deleted: 1, pending_nodes: 2 });
    click("Delete selected users");
    await screen.findByText("Users deleted: 1.");
    expect(screen.getByRole("alert").textContent).toContain("2 nodes still need to sync");
    expect(fetch).toHaveBeenLastCalledWith("/cleanup/execute", {
        method: "post", retry: 0, body: { filters, token: preview.token, ids: [2], confirm_count: 1, confirm_admin: "Ava" },
    });
    expect(screen.queryByLabelText("sam")).toBeNull();
});

it("discards changed filters, selection confirmations and stale previews", async () => {
    await setup();
    click("Preview users");
    await screen.findByLabelText("sam");
    expect(fetch).toHaveBeenCalledWith("/cleanup/preview", expect.objectContaining({
        body: { status: "disabled", months: 6, admin_id: null, service_id: null },
    }));
    change("Minimum months in this status", "7");
    expect(screen.queryByLabelText("sam")).toBeNull();
    click("Preview users");
    fireEvent.click(await screen.findByLabelText("sam"));
    change("Type 1 to confirm the number of users", "1");
    click("Select all");
    expect(screen.getByText("Active users selected for deletion: 1")).toBeTruthy();
    expect(screen.getByText("Delete selected users").hasAttribute("disabled")).toBe(true);
    change("Type 2 to confirm the number of users", "2");
    expect(screen.getByText("Delete selected users").hasAttribute("disabled")).toBe(true);
    fireEvent.click(screen.getByLabelText(en.cleanup.warning));
    vi.mocked(fetch).mockRejectedValueOnce({ status: 409 });
    click("Delete selected users");
    expect((await screen.findByRole("alert")).textContent).toBe(en.cleanup.conflict);
    expect(screen.queryByLabelText("sam")).toBeNull();
});

it("shows the server error on a failed Persian preview", async () => {
    await setup("fa");
    vi.mocked(fetch).mockRejectedValueOnce({ data: { detail: "Access denied" } });
    click(fa.cleanup.preview);
    expect((await screen.findByRole("alert")).textContent).toBe("Access denied");
});

it("clears the owner and prompts for a new selection after an empty search", async () => {
    await setup();
    change("Admin", "8");
    change("Search admins by username", "missing");
    expect(screen.getByText(en.cleanup.empty)).toBeTruthy();
    expect(screen.getByText(en.cleanup.choose)).toBeTruthy();
    expect((screen.getByLabelText("Admin") as HTMLSelectElement).value).toBe("");
});

it("blocks expired previews and clears selection when refreshed", async () => {
    await setup();
    vi.mocked(fetch).mockResolvedValueOnce({ ...preview, token: "100.abcdef" });
    click("Preview users");
    await screen.findByText(en.cleanup.conflict);
    click("Select all");
    fireEvent.click(screen.getByLabelText(en.cleanup.warning));
    change("Type 2 to confirm the number of users", "2");
    expect(screen.getByText("Delete selected users").hasAttribute("disabled")).toBe(true);
    click("Refresh preview");
    await screen.findByText(/valid for 5 minutes/);
    expect(screen.getByText(en.cleanup.exclusions)).toBeTruthy();
    expect(screen.queryByText("Delete selected users")).toBeNull();
});

it("quotes exported preview values and neutralizes formula prefixes", () => {
    expect(cleanupCsv([{ ...item, username: '=a,"b"' }])).toContain(`"'=a,""b"""`);
});
