import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Route } from "@marzneshin/routes/__root";
import { useTheme } from "./theme-provider";

vi.mock("@marzneshin/common/components", () => ({
    TooltipProvider: ({ children }: React.PropsWithChildren) => children,
    Loading: () => null,
}));
vi.mock("@marzneshin/common/utils", () => import("@marzneshin/common/utils/query-client"));
vi.mock("@tanstack/react-router", async (importOriginal) => ({
    ...await importOriginal<typeof import("@tanstack/react-router")>(),
    Outlet: function ThemeControl() {
        const { setTheme } = useTheme();
        return <button onClick={() => setTheme("light")}>Light</button>;
    },
}));

const Root = Route.options.component!;
const html = document.documentElement;

afterEach(() => {
    localStorage.removeItem("ui-theme");
    html.classList.remove("dark", "light");
    vi.unstubAllGlobals();
});

describe("Dashboard theme", () => {
    it("defaults to dark on a fresh visit", () => {
        render(<Root />);
        expect(html).toHaveClass("dark");
    });

    it("applies a theme change and remembers it across visits", () => {
        const firstVisit = render(<Root />);
        fireEvent.click(screen.getByRole("button", { name: "Light" }));
        expect(html).toHaveClass("light");
        expect(html).not.toHaveClass("dark");
        expect(localStorage.getItem("ui-theme")).toBe("light");

        firstVisit.unmount();
        html.classList.remove("light");
        render(<Root />);
        expect(html).toHaveClass("light");
    });

    it("resolves a saved system preference using the browser color scheme", () => {
        localStorage.setItem("ui-theme", "system");
        vi.stubGlobal("matchMedia", () => ({ matches: false }));
        render(<Root />);
        expect(html).toHaveClass("light");
        expect(localStorage.getItem("ui-theme")).toBe("system");
    });
});
