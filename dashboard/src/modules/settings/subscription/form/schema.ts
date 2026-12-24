import { z } from "zod";

const version = z
    .string()
    .trim()
    .regex(/^(\d{1,9}(\.\d{1,9}){0,3})?$/, {
        message: "page.settings.subscription-settings.invalid-version",
    })
    .transform((value) => value || null);

export const schema = z.object({
    rules: z.array(
        z.object({
            pattern: z.string(),
            result: z.enum(["xray", "sing-box", "clash", "clash-meta", "block", "links", "base64-links", "template"]),
            min_version: version.nullish(),
            template_id: z.number().int().nullish(),
            xray_format: z.enum(["classic", "flat"]).optional(),
        })
    ),
    // url_prefix: z.string().default(""),
    shuffle_configs: z.boolean(),
    placeholder_if_disabled: z.boolean(),
    placeholder_remark: z.string(),
    template_on_acceptance: z.boolean().default(false),
    profile_title: z.string().default(""),
    support_link: z.string().default(""),
    update_interval: z.coerce.number().int().default(0),
})

export type Schema = z.infer<typeof schema>
