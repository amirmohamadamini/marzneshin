import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fetch } from "@marzneshin/common/utils";
import english from "../../../public/locales/en.json";
import { StatisticsPage } from "./index";
import type { AdminStats, Overview } from "./overview.query";

const isSudo = vi.hoisted(() => vi.fn());
vi.mock("@marzneshin/modules/auth", () => ({
    useAuth: (select: (state: { isSudo: () => boolean }) => boolean) => select({ isSudo }),
}));

vi.mock("@marzneshin/common/utils", async (importOriginal) => ({
    ...(await importOriginal<typeof import("@marzneshin/common/utils")>()),
    fetch: vi.fn(),
}));

vi.mock("./traffic", async (importOriginal) => ({
    ...(await importOriginal<typeof import("./traffic")>()),
    TrafficChart: () => null,
}));

const alice: AdminStats = {
    id: 1,
    username: "Alice",
    total: 14,
    active: 10,
    online: 4,
    expired: 3,
    limited: 1,
    traffic: 2048,
};
const bob: AdminStats = {
    id: 2,
    username: "Bob",
    total: 21,
    active: 15,
    online: 7,
    expired: 5,
    limited: 1,
    traffic: 1024,
};

const aliceOverview: Overview = {
    admins: [alice, bob],
    traffic: alice.traffic,
    series: [],
    users: [{ username: "alice-user", traffic: alice.traffic }],
    nodes: [{ id: 1, name: "node-one", traffic: alice.traffic }],
};

const globalOverview: Overview = {
    ...aliceOverview,
    traffic: alice.traffic + bob.traffic,
    users: [...aliceOverview.users, { username: "bob-user", traffic: bob.traffic }],
};

async function renderStatistics(sudo: boolean) {
    isSudo.mockReturnValue(sudo);
    const queryClient = new QueryClient();
    const i18n = createInstance();
    await i18n.init({ lng: "en", resources: { en: { translation: english } } });
    render(
        <QueryClientProvider client={queryClient}>
            <I18nextProvider i18n={i18n}>
                <StatisticsPage />
            </I18nextProvider>
        </QueryClientProvider>,
    );
}

describe("Statistics page", () => {
    beforeEach(() => {
        vi.mocked(fetch).mockReset();
    });

    it("sorts the sudo comparison and updates the overview when the admin and period change", async () => {
        vi.mocked(fetch).mockImplementation(async (_path, options) =>
            options?.query?.admin_id === alice.id ? aliceOverview : globalOverview,
        );
        await renderStatistics(true);

        const comparison = await screen.findByRole("table");
        const adminRows = () => within(comparison).getAllByRole("row").slice(1);
        expect(adminRows()[0]).toHaveTextContent("Alice");
        fireEvent.click(within(comparison).getByRole("button", { name: "Total users" }));
        expect(adminRows()[0]).toHaveTextContent("Bob");
        expect(screen.getByText("bob-user")).toBeInTheDocument();

        fireEvent.click(within(comparison).getByRole("button", { name: "Alice" }));
        await waitFor(() =>
            expect(fetch).toHaveBeenLastCalledWith(
                "/system/stats/overview",
                expect.objectContaining({
                    query: { days: 7, admin_id: alice.id },
                }),
            ),
        );
        expect(await screen.findByText("alice-user")).toBeInTheDocument();
        expect(screen.queryByText("bob-user")).not.toBeInTheDocument();
        expect(screen.getByRole("combobox", { name: "Admin" })).toHaveValue("1");
        expect(screen.getByRole("button", { name: "Alice" })).toHaveAttribute("aria-pressed", "true");
        expect(screen.getByRole("heading", { name: "Top nodes by traffic" })).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "30d" }));
        await waitFor(() =>
            expect(fetch).toHaveBeenLastCalledWith(
                "/system/stats/overview",
                expect.objectContaining({
                    query: { days: 30, admin_id: alice.id },
                }),
            ),
        );
    });

    it("shows user rankings and hides comparison, admin selection, and node rankings for regular admins", async () => {
        vi.mocked(fetch).mockResolvedValue({ ...aliceOverview, admins: [alice] });
        await renderStatistics(false);

        expect(await screen.findByText("alice-user")).toBeInTheDocument();
        expect(screen.queryByRole("heading", { name: "Admin comparison" })).not.toBeInTheDocument();
        expect(screen.queryByRole("combobox", { name: "Admin" })).not.toBeInTheDocument();
        expect(screen.queryByRole("heading", { name: "Top nodes by traffic" })).not.toBeInTheDocument();
        expect(screen.queryByText("node-one")).not.toBeInTheDocument();
        expect(fetch).toHaveBeenCalledWith(
            "/system/stats/overview",
            expect.objectContaining({
                query: { days: 7, admin_id: undefined },
            }),
        );
    });
});
