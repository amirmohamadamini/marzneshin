import { expect, it, vi } from "vitest";
import { fetch } from "@marzneshin/common/utils";
import { backendPollInterval, fetchNodeBackendStats } from "./backend-stats.query";

vi.mock("@marzneshin/common/utils", () => ({ fetch: vi.fn() }));

it("keeps a stopped backend distinct from a failed poll and backs off", async () => {
    const signal = new AbortController().signal;
    const poll = () => fetchNodeBackendStats({ queryKey: ["nodes", 1, "xray", "stats"], signal });
    vi.mocked(fetch).mockResolvedValueOnce({ running: false }).mockRejectedValueOnce(new Error("offline"));
    await expect(poll()).resolves.toEqual({ running: false });
    expect(fetch).toHaveBeenCalledWith("/nodes/1/xray/stats", { signal, retry: 0 });
    await expect(poll()).rejects.toThrow("offline");
    expect(backendPollInterval(true)).toBe(30_000);
    expect(backendPollInterval(false)).toBe(5_000);
});
