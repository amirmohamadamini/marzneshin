import "@testing-library/jest-dom/vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuTrigger,
} from "@marzneshin/common/components/ui/dropdown-menu";
import { ThemeProvider } from "../theme-provider";
import { ThemeToggle } from "./index";

vi.mock("@marzneshin/common/components", () => import("@marzneshin/common/components/ui/dropdown-menu"));
vi.mock("@marzneshin/common/utils", () => import("@marzneshin/common/utils/cn"));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

afterEach(() => {
    localStorage.removeItem("test-theme");
    document.documentElement.classList.remove("dark", "light");
});

it.each(["Enter", " "])("selects the focused theme with %j", async (key) => {
    render(
        <ThemeProvider defaultTheme="dark" storageKey="test-theme">
            <DropdownMenu defaultOpen>
                <DropdownMenuTrigger>Menu</DropdownMenuTrigger>
                <DropdownMenuContent>
                    <ThemeToggle />
                </DropdownMenuContent>
            </DropdownMenu>
        </ThemeProvider>
    );

    const theme = await screen.findByRole("menuitem", { name: "theme" });
    fireEvent.keyDown(theme, { key: "Enter" });
    const dark = await screen.findByRole("menuitemradio", { name: "dark" });
    expect(dark).toHaveAttribute("aria-checked", "true");
    const light = screen.getByRole("menuitemradio", { name: "light" });
    act(() => light.focus());
    fireEvent.keyDown(light, { key });
    expect(document.documentElement).toHaveClass("light");
    expect(localStorage.getItem("test-theme")).toBe("light");
});
