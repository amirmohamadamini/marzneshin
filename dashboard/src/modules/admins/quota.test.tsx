import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, expect, it, vi } from "vitest";
import { fetch } from "@marzneshin/common/utils";
import en from "../../../public/locales/en.json";
import fa from "../../../public/locales/fa.json";
import { AdminQuotaSettings } from "./components/dialogs/settings/quota-settings";
import type { AdminQuota, AdminType } from "./types";

vi.mock("@marzneshin/common/utils", async (original) => ({
    ...(await original<typeof import("@marzneshin/common/utils")>()),
    fetch: vi.fn(),
}));

const GiB = 1024 ** 3;
const quota: AdminQuota = {
    mode: "allocated", traffic_limit: 10 * GiB, user_limit: 40,
    warning_percent: 80, expires_at: "2028-07-01T10:00:00Z", monthly: true,
    used_traffic: 6 * GiB, reserved_traffic: 2 * GiB, user_count: 7, status: "warning",
};

async function setup(current: AdminQuota | null = quota, language = "en") {
    const admin: AdminType = {
        id: 2, username: "reseller", is_sudo: false, enabled: true,
        all_services_access: false, modify_users_access: false, service_ids: [],
        subscription_url_prefix: "", users_data_usage: 0, quota: current,
    };
    const i18n = createInstance();
    await i18n.init({ lng: language, resources: { en: { translation: en }, fa: { translation: fa } } });
    const cancel = vi.fn();
    render(
        <QueryClientProvider client={new QueryClient()}>
            <I18nextProvider i18n={i18n}>
                <AdminQuotaSettings admin={admin} onCancel={cancel} />
            </I18nextProvider>
        </QueryClientProvider>,
    );
    return cancel;
}

beforeEach(() => {
    vi.mocked(fetch).mockReset().mockResolvedValue(quota);
});

it("requires a finite allocation and sends only writable fields in bytes", async () => {
    const close = await setup(null);
    fireEvent.click(screen.getByRole("button", { name: "Allocated traffic" }));
    const traffic = screen.getByLabelText("Traffic limit (GiB)");
    expect(traffic.hasAttribute("required")).toBe(true);
    fireEvent.change(traffic, { target: { value: "12.5" } });
    fireEvent.change(screen.getByLabelText("Maximum users"), { target: { value: "120" } });
    fireEvent.change(screen.getByLabelText("Expires (UTC)"), { target: { value: "2028-05-01T02:05" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByText("Save changes"));
    await waitFor(() => expect(close).toHaveBeenCalledOnce());
    expect(fetch).toHaveBeenCalledWith("/admins/reseller/quota", {
        method: "put", retry: 0,
        body: { mode: "allocated", traffic_limit: 12.5 * GiB, user_limit: 120,
            expires_at: "2028-05-01T02:05Z", monthly: true, warning_percent: 80 },
    });
});

it("supports unlimited actual consumption and keeps failed edits open", async () => {
    const close = await setup();
    vi.mocked(fetch).mockRejectedValueOnce(new Error("Cannot save"));
    fireEvent.click(screen.getByRole("button", { name: "Actual consumption" }));
    for (const label of ["Maximum users", "Traffic limit (GiB)", "Expires (UTC)"]) {
        fireEvent.change(screen.getByLabelText(label), { target: { value: "" } });
    }
    fireEvent.click(screen.getByText("Save changes"));
    expect((await screen.findByRole("alert")).textContent).toBe("Cannot save");
    expect(fetch).toHaveBeenCalledWith("/admins/reseller/quota", expect.objectContaining({
        body: { mode: "actual", traffic_limit: null, user_limit: null,
            expires_at: null, monthly: true, warning_percent: 80 },
    }));
    expect(close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Cancel"));
    expect(close).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenCalledOnce();
});

it("counts outstanding reservations and requires confirmation to reset", async () => {
    await setup();
    expect(screen.getByText("8 GiB / 10 GiB")).toBeTruthy();
    fireEvent.click(screen.getByText("Reset traffic usage"));
    const dialog = within(screen.getByRole("alertdialog"));
    expect(dialog.getByText(/reseller/)).toBeTruthy();
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("button", { name: "Reset traffic usage" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledWith("/admins/reseller/quota/reset", {
        method: "post", retry: 0,
    }));
    expect(fetch).toHaveBeenCalledOnce();
});

it("shows Persian labels and an explanation of suspended access", async () => {
    await setup({ ...quota, status: "expired" }, "fa");
    expect(screen.getByText(fa.quota.status.expired)).toBeTruthy();
    expect(screen.getByText(fa.quota.paused)).toBeTruthy();
    expect(screen.getByLabelText(fa.quota.trafficLimit)).toBeTruthy();
});
