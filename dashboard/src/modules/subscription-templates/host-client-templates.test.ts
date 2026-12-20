import { describe, expect, it } from "vitest";
import { ClientOverrideSchema } from "./host-client-templates";

describe("ClientOverrideSchema", () => {
    it("parses JSON text into an object", () => {
        expect(ClientOverrideSchema.parse('{"udp": false}')).toEqual({ udp: false });
    });
    it("treats empty input as no override", () => {
        expect(ClientOverrideSchema.parse("")).toBeNull();
        expect(ClientOverrideSchema.parse("{}")).toBeNull();
        expect(ClientOverrideSchema.parse(null)).toBeNull();
    });
    it("keeps objects as they are", () => {
        expect(ClientOverrideSchema.parse({ a: 1 })).toEqual({ a: 1 });
    });
    it("rejects invalid JSON and non-objects", () => {
        expect(ClientOverrideSchema.safeParse("{bad").success).toBe(false);
        expect(ClientOverrideSchema.safeParse("[1]").success).toBe(false);
    });
});
