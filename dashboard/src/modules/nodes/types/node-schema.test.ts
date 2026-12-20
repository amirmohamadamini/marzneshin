import { describe, expect, it } from "vitest";
import { NodeSchema } from ".";

const node = {
    name: "DE",
    address: "1.2.3.4",
    port: 62050,
    status: "none",
    usage_coefficient: 1,
    connection_backend: "grpclib",
};

const valid = (extra: Record<string, unknown>) =>
    NodeSchema.safeParse({ ...node, ...extra }).success;

describe("NodeSchema proxy_url", () => {
    it.each([
        "",
        null,
        undefined,
        "socks5://127.0.0.1:1080",
        "socks5://user:p:ss@proxy.example.com:1080",
        "socks5://user:***@proxy.example.com:1080",
        "socks4://10.0.0.1:1080/",
        "HTTP://[::1]:3128",
    ])("accepts %s", (proxy_url) => {
        expect(valid({ proxy_url })).toBe(true);
    });

    it.each([
        "https://proxy.example.com:443",
        "socks5://proxy.example.com",
        "socks5://proxy.example.com:1080/path",
        "proxy.example.com:1080",
    ])("rejects %s", (proxy_url) => {
        expect(valid({ proxy_url })).toBe(false);
    });

    it("needs the grpclib backend", () => {
        const result = NodeSchema.safeParse({
            ...node,
            connection_backend: "grpcio",
            proxy_url: "socks5://127.0.0.1:1080",
        });
        expect(result.success).toBe(false);
        expect(result.error?.issues[0].path).toEqual(["proxy_url"]);
        expect(valid({ connection_backend: "grpcio", proxy_url: "" })).toBe(
            true,
        );
    });
});
