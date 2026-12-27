import { z } from "zod";
import { DATA_LIMIT_METRIC } from "@marzneshin/modules/users";

export const UserSchema = z.object({
    protected_from_cleanup: z.boolean().optional(),
    username: z.string().min(1, { message: "Username is required" }),
    note: z.string().nullable(),
    data_limit: z
        .union([z.string().transform((str) => Number(str)), z.number()])
        .refine((val) => val >= 0, { message: "The minimum number is 0" })
        .refine((val) => val * DATA_LIMIT_METRIC <= 2 ** 50, { message: "The maximum number is 1048576" })
        .transform((val) => Math.round(val * DATA_LIMIT_METRIC))
        .nullable()
        .optional(),
    data_limit_reset_strategy: z
        .enum(["no_reset", "day", "week", "month", "year"])
        .or(z.number())
        .or(z.string())
        .nullable()
        .optional(),
    expire_strategy: z.enum(["never", "fixed_date", "start_on_first_use"]),
    usage_duration: z.number()
        .min(1, { message: "The duration must be more than 0" })
        .max(100 * 365 * 24 * 60 * 60, { message: "The maximum is 36500 days" })
        .nullable().optional(),
    activation_deadline: z.string().or(z.date()).nullable().optional(),
    expire_date: z.string().or(z.date()).nullable().optional(),
    service_ids: z
        .array(z.number().or(z.string()))
        .nonempty({ message: "At least one service is required" })
        .transform((v) => v.map(Number)),
});

export type UserMutationType = z.infer<typeof UserSchema>;
