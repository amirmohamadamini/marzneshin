import { describe, expect, it } from "vitest";
import { issuesFromError } from "./api";

describe("issuesFromError", () => {
    it("passes lint issues through", () => {
        const issue = {
            severity: "error",
            message: "bad",
            line: 1,
            column: 2,
            path: null,
        };
        expect(
            issuesFromError({ data: { detail: { issues: [issue] } } }),
        ).toEqual([issue]);
    });

    it("always returns at least one issue to show", () => {
        const issues = issuesFromError({
            message: "Unprocessable",
            data: { detail: { issues: [] } },
        });
        expect(issues).toHaveLength(1);
        expect(issues[0].message).toBe("Unprocessable");
    });
});
