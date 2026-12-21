import { describe, expect, it, vi } from "vitest";
import { NodeSchema, nodeSchemaFor } from ".";

vi.mock("i18next", () => ({ default: { t: (key: string) => key } }));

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
        "socks5://user:p:ss@localhost:1080",
        "socks4://10.0.0.1:1080/",
        "HTTP://[::1]:3128",
        "socks5://localhost:1",
        "socks5://localhost:65535",
        // The password is "x:***", not the mask.
        "socks5://user:x:***@localhost:1080",
    ])("accepts %s", (proxy_url) => {
        expect(valid({ proxy_url })).toBe(true);
    });

    it.each([
        "https://proxy.example.com:443",
        "socks5://proxy.example.com",
        "socks5://proxy.example.com:1080/path",
        "proxy.example.com:1080",
        "socks5://proxy.example.com:0",
        "socks5://proxy.example.com:65536",
        "socks5://proxy.example.com:99999",
        // A new node cannot reuse a masked password.
        "socks5://user:***@localhost:1080",
    ])("rejects %s", (proxy_url) => {
        expect(valid({ proxy_url })).toBe(false);
    });

    describe("with a saved masked proxy", () => {
        const saved = "socks5://user:***@localhost:1080";
        const check = (proxy_url: string) =>
            nodeSchemaFor(saved).safeParse({ ...node, proxy_url });

        it("keeps the unchanged masked value", () => {
            expect(check(saved).success).toBe(true);
            expect(check("").success).toBe(true);
            expect(check("socks5://user:fresh@other:1080").success).toBe(true);
        });

        it.each([
            "socks5://user:***@localhost:1081",
            "socks5://user:***@other:1080",
            "socks5://other:***@localhost:1080",
            "http://user:***@localhost:1080",
        ])("asks for the password again for %s", (proxy_url) => {
            const result = check(proxy_url);
            expect(result.success).toBe(false);
            expect(result.error?.issues[0].message).toBe(
                "page.nodes.proxy_url_reenter",
            );
        });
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
