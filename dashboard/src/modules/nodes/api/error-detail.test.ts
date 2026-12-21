import { describe, expect, it } from "vitest";
import { errorDetail } from "./error-detail";

describe("errorDetail", () => {
    it("shows the panel's message for a refused node change", () => {
        const error = Object.assign(new Error('[PUT] "/nodes/1": 422'), {
            data: { detail: "The proxy changed, so enter its password again instead of ***." },
        });
        expect(errorDetail(error)).toBe(
            "The proxy changed, so enter its password again instead of ***.",
        );
    });

    it("falls back to the error message", () => {
        expect(errorDetail(new Error("offline"))).toBe("offline");
        const validation = Object.assign(new Error("422"), {
            data: { detail: [{ msg: "x" }] },
        });
        expect(errorDetail(validation)).toBe("422");
    });
});
