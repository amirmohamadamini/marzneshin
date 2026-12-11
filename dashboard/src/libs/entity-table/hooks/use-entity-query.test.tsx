import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { it, expect } from "vitest";
import { useEntityQuery } from "./use-entity-query";

it("keeps loaded rows during refresh and clears them for a new page", async () => {
    const client = new QueryClient();
    const page = { entities: [{ id: 1 }], pageCount: 2 };
    let resolve!: (value: typeof page) => void;
    const fetchPage = () => new Promise<typeof page>((done) => { resolve = done; });
    const { result, rerender, unmount } = renderHook(
        (number) => useEntityQuery(["users", number], fetchPage),
        {
            initialProps: 1,
            wrapper: ({ children }) => (
                <QueryClientProvider client={client}>{children}</QueryClientProvider>
            ),
        },
    );

    expect(result.current.isLoading).toBe(true);
    act(() => resolve(page));
    await waitFor(() => expect(result.current.data).toEqual(page));
    act(() => { void client.invalidateQueries({ queryKey: ["users"] }); });
    expect(client.isFetching()).toBe(1);
    expect(result.current.isLoading).toBe(false);
    expect(result.current.data.entities).toEqual(page.entities);
    act(() => resolve({ ...page, entities: [{ id: 2 }] }));
    await waitFor(() => expect(result.current.data.entities).toEqual([{ id: 2 }]));

    rerender(2);
    expect(result.current.isLoading).toBe(true);
    expect(result.current.data.entities).toEqual([]);
    unmount();
    client.clear();
});
