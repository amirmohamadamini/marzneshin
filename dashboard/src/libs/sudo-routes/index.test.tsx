import { act, render, screen, waitFor } from "@testing-library/react";
import {
    createMemoryHistory,
    createRootRoute,
    createRoute,
    createRouter,
    RouterProvider,
} from "@tanstack/react-router";
import { StrictMode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fetch, queryClient } from "@marzneshin/common/utils";
import { useAuth } from "@marzneshin/modules/auth";
import { Route as dashboardFileRoute } from "@marzneshin/routes/_dashboard";
import { SudoRoute } from "./index";

vi.mock("@marzneshin/common/utils", () => ({ fetch: vi.fn(), queryClient: { clear: vi.fn() } }));
vi.mock("@marzneshin/common/components", () => ({}));
vi.mock("@marzneshin/features/sidebar", () => ({}));
vi.mock("@marzneshin/features/sidebar/use-panel-toggle", () => ({}));
vi.mock("@marzneshin/features/search-command", () => ({}));
vi.mock("@marzneshin/features/bottom-menu", () => ({}));

const ProtectedPage = vi.fn(() => <h1>Protected dashboard</h1>);

function renderDashboard(path: string) {
    const rootRoute = createRootRoute();
    const dashboard = createRoute({
        id: "_dashboard",
        getParentRoute: () => rootRoute,
        beforeLoad: dashboardFileRoute.options.beforeLoad,
    });
    const home = createRoute({
        path: "/",
        getParentRoute: () => dashboard,
        component: () => <h1>Dashboard</h1>,
    });
    const admins = createRoute({
        path: "/admins",
        getParentRoute: () => dashboard,
        component: () => (
            <SudoRoute>
                <ProtectedPage />
            </SudoRoute>
        ),
    });
    const login = createRoute({
        path: "/login",
        getParentRoute: () => rootRoute,
        component: () => <h1>Login</h1>,
    });
    const router = createRouter({
        routeTree: rootRoute.addChildren([dashboard.addChildren([home, admins]), login]),
        history: createMemoryHistory({ initialEntries: [path] }),
    });
    render(
        <StrictMode>
            <RouterProvider<typeof router> router={router} />
        </StrictMode>,
    );
    return router;
}

describe("sudo dashboard access", () => {
    beforeEach(() => {
        localStorage.clear();
        vi.mocked(fetch).mockReset();
        ProtectedPage.mockClear();
        vi.mocked(queryClient.clear).mockClear();
    });

    it("clears cached data and role on logout, including a same-account login", () => {
        const auth = useAuth.getState();
        auth.setSudo(true);
        auth.removeAuthToken();
        expect(auth.isSudo()).toBe(false);
        expect(queryClient.clear).toHaveBeenCalledTimes(1);
    });

    it("waits for the validated sudo role and loads the page with one request", async () => {
        let confirmAdmin!: (admin: { is_sudo: boolean }) => void;
        vi.mocked(fetch).mockReturnValue(new Promise((resolve) => {
            confirmAdmin = resolve;
        }));
        useAuth.getState().setSudo(false);

        renderDashboard("/admins");
        await waitFor(() => expect(fetch).toHaveBeenCalledWith("/admins/current"));
        expect(ProtectedPage).not.toHaveBeenCalled();

        confirmAdmin({ is_sudo: true });

        expect(await screen.findByRole("heading", { name: "Protected dashboard" })).toBeVisible();
        expect(useAuth.getState().isSudo()).toBe(true);
        expect(fetch).toHaveBeenCalledTimes(1);
    });

    it("redirects a non-sudo admin without mounting protected content", async () => {
        vi.mocked(fetch).mockResolvedValue({ is_sudo: false });
        useAuth.getState().setSudo(true);

        renderDashboard("/admins");

        expect(await screen.findByRole("heading", { name: "Login" })).toBeVisible();
        expect(useAuth.getState().isSudo()).toBe(false);
        expect(ProtectedPage).not.toHaveBeenCalled();
        expect(fetch).toHaveBeenCalledTimes(1);
    });

    it("redirects when the session check fails", async () => {
        vi.mocked(fetch).mockRejectedValue(new Error("Unauthorized"));

        renderDashboard("/admins");

        expect(await screen.findByRole("heading", { name: "Login" })).toBeVisible();
        expect(ProtectedPage).not.toHaveBeenCalled();
        expect(fetch).toHaveBeenCalledTimes(1);
    });

    it("checks the current role again on a later navigation", async () => {
        vi.mocked(fetch)
            .mockResolvedValueOnce({ is_sudo: true })
            .mockResolvedValueOnce({ is_sudo: false });
        const router = renderDashboard("/");
        expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeVisible();

        vi.mocked(queryClient.clear).mockClear();
        await act(async () => {
            await router.navigate({ to: "/admins" });
        });

        expect(await screen.findByRole("heading", { name: "Login" })).toBeVisible();
        expect(ProtectedPage).not.toHaveBeenCalled();
        expect(fetch).toHaveBeenCalledTimes(2);
        expect(queryClient.clear).toHaveBeenCalledTimes(1);
    });

    it("clears cached data when the same account loses sudo access", async () => {
        vi.mocked(fetch)
            .mockResolvedValueOnce({ username: "staff", is_sudo: true })
            .mockResolvedValueOnce({ username: "staff", is_sudo: false });
        const router = renderDashboard("/");
        await screen.findByRole("heading", { name: "Dashboard" });
        vi.mocked(queryClient.clear).mockClear();
        await act(async () => { await router.navigate({ to: "/admins" }); });
        expect(await screen.findByRole("heading", { name: "Login" })).toBeVisible();
        expect(queryClient.clear).toHaveBeenCalledTimes(1);
        expect(ProtectedPage).not.toHaveBeenCalled();
    });

    it("keeps the same admin's cache and clears it on account changes", async () => {
        vi.mocked(fetch)
            .mockResolvedValueOnce({ username: "alice", is_sudo: true })
            .mockResolvedValueOnce({ username: "alice", is_sudo: true })
            .mockResolvedValueOnce({ username: "bob", is_sudo: true });
        const router = renderDashboard("/");
        await screen.findByRole("heading", { name: "Dashboard" });
        vi.mocked(queryClient.clear).mockClear();
        await act(async () => { await router.navigate({ to: "/admins" }); });
        expect(queryClient.clear).not.toHaveBeenCalled();
        await act(async () => { await router.navigate({ to: "/" }); });
        expect(queryClient.clear).toHaveBeenCalledTimes(1);
    });
});
