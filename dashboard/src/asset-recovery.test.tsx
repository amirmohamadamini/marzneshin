import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AssetRecovery } from "./asset-recovery";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it("offers one dismissible reload prompt without discarding the page", () => {
    render(<><AssetRecovery /><input defaultValue="unsaved" /></>);
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent(window, new Event("vite:preloadError"));
    fireEvent(window, new Event("vite:preloadError"));
    expect(screen.getByRole("button", { name: "reloadPanel" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "close" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByDisplayValue("unsaved")).toBeVisible();
});
