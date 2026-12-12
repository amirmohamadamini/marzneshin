import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { expect, it, vi } from "vitest";
import english from "../../../public/locales/en.json";
import persian from "../../../public/locales/fa.json";
import { EntityTable } from "./entity-table";
import type { EntityQueryKeyType } from "./hooks";

async function renderTable(pages: number, language = "en") {
    const client = new QueryClient();
    const i18n = createInstance();
    await i18n.init({ lng: language, resources: {
        en: { translation: english },
        fa: { translation: persian },
    } });
    const fetchEntity = vi.fn(async ({ queryKey }: EntityQueryKeyType) => ({
        entities: pages ? [{ username: "user" + queryKey[1].page }] : [],
        pageCount: queryKey[2] ? 1 : pages,
    }));
    render(
        <QueryClientProvider client={client}>
            <I18nextProvider i18n={i18n}>
                <EntityTable
                    columns={[{ accessorKey: "username" }]}
                    entityKey="users"
                    primaryFilter="username"
                    fetchEntity={fetchEntity}
                />
            </I18nextProvider>
        </QueryClientProvider>
    );
    return fetchEntity;
}

it("keeps API pages one-based and disables Next on the real last page", async () => {
    const fetchEntity = await renderTable(9);
    await screen.findByText("Page 1 of 9");
    const button = (name: string) => screen.getByRole("button", { name });
    expect(button(english.table.previous)).toBeDisabled();
    fireEvent.click(button(english.table.next));
    await screen.findByText("Page 2 of 9");
    fireEvent.click(button(english.table.last));
    await screen.findByText("Page 9 of 9");
    expect(button(english.table.next)).toBeDisabled();
    expect(button(english.table.last)).toBeDisabled();
    fireEvent.click(button(english.table.previous));
    await screen.findByText("Page 8 of 9");
    fireEvent.click(button(english.table.first));
    await screen.findByText("Page 1 of 9");
    expect(fetchEntity.mock.calls.map(([{ queryKey }]) => queryKey[1].page)).toEqual([1, 2, 9, 8, 1]);
});

it("resets search to page one with localized controls", async () => {
    const fetchEntity = await renderTable(3, "fa");
    await screen.findByText("user1");
    const next = screen.getByRole("button", { name: persian.table.next });
    fireEvent.click(next);
    await screen.findByText("user2");
    fireEvent.change(screen.getByRole("textbox", { name: "فیلتر یوزرنیم" }), { target: { value: "test" } });
    await waitFor(() => expect(fetchEntity.mock.calls.at(-1)?.[0].queryKey[2]).toBe("test"));
    await screen.findByText("صفحهٔ ۱ از ۱");
    expect(next).toBeDisabled();
    expect(fetchEntity.mock.calls.at(-1)?.[0].queryKey[1].page).toBe(1);
});

it("does not offer another page for empty results", async () => {
    await renderTable(0);
    await screen.findByText(english.table["no-result"]);
    expect(screen.getByRole("button", { name: english.table.next })).toBeDisabled();
    expect(screen.queryByText(/Page 1 of 0/)).toBeNull();
});

it("returns to the first API page when the page size changes", async () => {
    const fetchEntity = await renderTable(9);
    await screen.findByText("Page 1 of 9");
    fireEvent.click(screen.getByRole("button", { name: english.table.last }));
    await screen.findByText("Page 9 of 9");
    const selector = screen.getByRole("combobox", { name: english.table["row-per-page"] });
    // Radix scrolls the focused option into view, which jsdom cannot do.
    const original = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = vi.fn();
    try {
        fireEvent.keyDown(selector, { key: "Enter" });
        fireEvent.click(await screen.findByRole("option", { name: "20" }));
    } finally {
        HTMLElement.prototype.scrollIntoView = original;
        localStorage.removeItem("marzneshin-table-row-per-page-users");
    }
    await screen.findByText("Page 1 of 9");
    expect(fetchEntity.mock.calls.at(-1)?.[0].queryKey[1]).toEqual({ page: 1, size: 20 });
});
