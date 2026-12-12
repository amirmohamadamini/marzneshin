import { expect, it } from "vitest";
import { zodResolver } from "@hookform/resolvers/zod";
import { schema } from "./schema";

const settings = {
    rules: [{ pattern: "example", result: "links" as const }],
    shuffle_configs: false,
    placeholder_if_disabled: true,
    placeholder_remark: "disabled",
};

it("preserves existing subscription rules and resolves form defaults", async () => {
    const resolve = zodResolver(schema);
    const result = await resolve({ ...settings, update_interval: "12" }, undefined, {
        fields: {},
        shouldUseNativeValidation: false,
    });
    expect(result.errors).toEqual({});
    expect(result.values).toEqual({
        ...settings,
        update_interval: 12,
        template_on_acceptance: false,
        profile_title: "",
        support_link: "",
    });
});

it("keeps invalid rule results and fractional intervals out of submissions", () => {
    expect(schema.safeParse({ ...settings, update_interval: "2.5" }).success).toBe(false);
    expect(schema.safeParse({ ...settings, rules: [{ pattern: "x", result: "unknown" }] }).success).toBe(false);
});
