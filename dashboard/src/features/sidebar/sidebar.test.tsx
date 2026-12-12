import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import {
    createMemoryHistory,
    createRootRoute,
    createRoute,
    createRouter,
    RouterProvider,
} from "@tanstack/react-router";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { describe, expect, it, vi } from "vitest";
import { DashboardBottomMenu } from "@marzneshin/features/bottom-menu";
import { commandGroups } from "../search-command/commands";
import { DashboardSidebar } from "./sidebar";

const isSudo = vi.hoisted(() => vi.fn());
vi.mock("@marzneshin/modules/auth", () => ({ useAuth: () => ({ isSudo }) }));

async function renderNavigation(
    sudo: boolean,
    { mobile = false, collapsed = false }: { mobile?: boolean; collapsed?: boolean } = {},
) {
    isSudo.mockReturnValue(sudo);
    const root = createRootRoute({
        component: () => mobile
            ? <DashboardBottomMenu variant={sudo ? "sudo-admin" : "admin"} />
            : <DashboardSidebar collapsed={collapsed} />,
    });
    const users = createRoute({ getParentRoute: () => root, path: "/users" });
    const statistics = createRoute({ getParentRoute: () => root, path: "/statistics" });
    const router = createRouter({
        routeTree: root.addChildren([users, statistics]),
        history: createMemoryHistory({ initialEntries: ["/"] }),
    });
    const i18n = createInstance();
    await i18n.init({
        lng: "en",
        resources: { en: { translation: { statistics: "Traffic overview", statsShort: "Stats" } } },
    });
    render(
        <I18nextProvider i18n={i18n}>
            <RouterProvider<typeof router> router={router} />
        </I18nextProvider>,
    );
    await screen.findByRole("navigation");
    return router;
}

describe("Dashboard navigation", () => {
    it.each([false, true])("matches command search with sidebar permissions (sudo: %s)", async (sudo) => {
        await renderNavigation(sudo);
        const groups = commandGroups(sudo);
        const pages = groups.filter(({ group }) => group !== "actions");
        expect(pages.flatMap(({ items }) => items.map(({ to }) => to))).toEqual(
            screen.getAllByRole("link").map((link) => link.getAttribute("href")),
        );
        const actions = groups.find(({ group }) => group === "actions");
        expect(actions?.items.map(({ to }) => to)).toEqual(sudo
            ? ["/users/create", "/services/create", "/nodes/create", "/admins/create"]
            : ["/users/create"]);
    });

    it("limits regular admins to Home, Statistics and Users", async () => {
        await renderNavigation(false);
        const links = screen.getAllByRole("link");
        expect(links.map((link) => link.getAttribute("href"))).toEqual(["/", "/statistics", "/users"]);
        expect(links[1]).toHaveAccessibleName("Traffic overview");
    });

    it("exposes service, node, host and system management to sudo admins", async () => {
        await renderNavigation(true);
        const links = screen.getAllByRole("link");
        expect(links[0]).toHaveAccessibleName("Home");
        expect(links[1]).toHaveAccessibleName("Traffic overview");
        expect(links.map((link) => link.getAttribute("href"))).toEqual([
            "/", "/statistics", "/users", "/services", "/nodes", "/hosts", "/admins", "/settings",
        ]);
    });

    it("keeps collapsed sidebar links named and hides group headings", async () => {
        await renderNavigation(false, { collapsed: true });
        const statistics = screen.getByRole("link", { name: "Traffic overview" });
        expect(statistics).toHaveAttribute("aria-label", "Traffic overview");
        expect(statistics).not.toHaveTextContent("Traffic overview");
        expect(statistics.closest("li")).toHaveClass("w-10", "h-10");
        expect(screen.queryByText("Dashboard")).not.toBeInTheDocument();
        expect(screen.queryByText("Management")).not.toBeInTheDocument();
    });

    it.each([
        ["Users", "/users"],
        ["Traffic overview", "/statistics"],
    ])("navigates to %s and moves the active highlight from Home", async (name, path) => {
        const router = await renderNavigation(false);
        const home = screen.getByRole("link", { name: "Home" });
        const destination = screen.getByRole("link", { name });
        expect(home.closest("li")).toHaveClass("bg-primary");
        fireEvent.click(destination);
        await waitFor(() => expect(router.state.location.pathname).toBe(path));
        expect(destination.closest("li")).toHaveClass("bg-primary");
        expect(home.closest("li")).not.toHaveClass("bg-primary");
    });

    it.each([
        { role: "regular", sudo: false, paths: ["/users", "/", "/statistics"] },
        { role: "sudo", sudo: true, paths: ["/users", "/services", "/", "/statistics", "/nodes", "/hosts"] },
    ])("opens Statistics from the $role admin bottom menu", async ({ sudo, paths }) => {
        const router = await renderNavigation(sudo, { mobile: true });
        expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(paths);
        const home = screen.getByRole("link", { name: "Home" });
        const statistics = screen.getByRole("link", { name: "Traffic overview" });
        if (sudo) expect(statistics).toHaveTextContent("Stats");
        expect(home).toHaveClass("bg-primary");
        fireEvent.click(statistics);
        await waitFor(() => expect(router.state.location.pathname).toBe("/statistics"));
        expect(statistics).toHaveClass("bg-primary");
        expect(home).not.toHaveClass("bg-primary");
    });
});
