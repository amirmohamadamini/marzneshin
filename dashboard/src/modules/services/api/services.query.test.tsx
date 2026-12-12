import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { fetch } from "@marzneshin/common/utils";
import { ServicesQueryFetchKey, useServiceAvailabilityQuery } from "./services.query";

vi.mock("@marzneshin/common/utils", () => ({ fetch: vi.fn() }));

it("reuses service availability on remount and refreshes after a service mutation", async () => {
    const client = new QueryClient();
    vi.mocked(fetch).mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    const mount = () => renderHook(useServiceAvailabilityQuery, {
        wrapper: ({ children }) => (
            <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
    });

    const first = mount();
    expect(first.result.current.data).toBeUndefined();
    await waitFor(() => expect(first.result.current.data).toBe(false));
    expect(fetch).toHaveBeenCalledWith("/services/available");
    first.unmount();

    const second = mount();
    expect(second.result.current.data).toBe(false);
    expect(fetch).toHaveBeenCalledTimes(1);
    await act(() => client.invalidateQueries({ queryKey: [ServicesQueryFetchKey] }));
    await waitFor(() => expect(second.result.current.data).toBe(true));
    expect(fetch).toHaveBeenCalledTimes(2);
    second.unmount();
    client.clear();
});
