import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, expect, it, vi } from "vitest";
import { fetch } from "@marzneshin/common/utils";
import en from "../../../public/locales/en.json";
import { AdminsMutationDialog } from "./components/dialogs/mutation";
import type { AdminType } from "./types";

vi.mock("@marzneshin/common/utils", async (original) => ({
    ...(await original<typeof import("@marzneshin/common/utils")>()),
    fetch: vi.fn(),
}));
vi.mock("@marzneshin/modules/services", () => ({ ServicesField: () => null }));
vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });

const admin: AdminType = {
    id: 2, username: "reseller", is_sudo: false, enabled: true,
    all_services_access: false, modify_users_access: false, service_ids: [],
    subscription_url_prefix: "", users_data_usage: 0,
};

async function setup() {
    const i18n = createInstance();
    await i18n.init({ lng: "en", resources: { en: { translation: en } } });
    render(
        <QueryClientProvider client={new QueryClient()}>
            <I18nextProvider i18n={i18n}>
                <AdminsMutationDialog entity={admin} onClose={vi.fn()} />
            </I18nextProvider>
        </QueryClientProvider>,
    );
}

const submit = () => fireEvent.click(screen.getByText("Submit"));
const saved = () => vi.mocked(fetch).mock.calls.map(([, options]) => options?.body);

beforeEach(() => {
    vi.mocked(fetch).mockReset().mockResolvedValue(admin);
});

it("saves an admin without changing the password", async () => {
    await setup();
    submit();
    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    expect(saved()[0]).toMatchObject({ username: "reseller", password: null });
});

it("keeps refusing a short new password until it is corrected", async () => {
    await setup();
    fireEvent.click(screen.getByText("Change"));
    const password = document.querySelector("input[type=password]") as HTMLInputElement;
    fireEvent.change(password, { target: { value: "1234567" } });
    for (let attempt = 0; attempt < 2; attempt++) {
        submit();
        await screen.findByText("Password must be at least 8 characters");
        // Let the submission finish before trying again.
        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(fetch).not.toHaveBeenCalled();
    }
    fireEvent.change(password, { target: { value: "12345678" } });
    submit();
    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    expect(saved()[0]).toMatchObject({ password: "12345678" });
});
