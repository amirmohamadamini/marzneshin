import type { StatusType } from "@marzneshin/common/types/status";
import { PowerOff, Zap, ZapOff } from "lucide-react";
import i18n from "i18next";
import { z } from "zod";

// Matches the panel check: scheme://host:port, optionally with user:password before the host
const PROXY_URL = /^(socks5|socks4|http):\/\/([^@/\s]+@)?(\[[^\]\s]+\]|[^@/\s:[\]]+):(\d{1,5})\/?$/i;
// The panel shows a saved proxy password as ***.
const MASKED = /^[a-z0-9]+:\/\/[^@/\s:]*:\*\*\*@/i;

const validProxyUrl = (v: string) => {
    const port = Number(PROXY_URL.exec(v)?.[4]);
    return port >= 1 && port <= 65535;
};

export const NodesStatus = {
    healthy: {
        label: "healthy",
        icon: Zap,
    },
    unhealthy: {
        label: "unhealthy",
        icon: ZapOff,
    },
    disabled: {
        label: "disabled",
        icon: PowerOff,
    },
    none: {
        label: "none",
        icon: null,
    },
} as Record<string, StatusType>;

/**
 * The node form schema. `saved` is the masked proxy URL the panel returned
 * for this node: only that exact value may keep *** as the password, so a
 * changed host, port, scheme or user needs the password typed again.
 */
export const nodeSchemaFor = (saved?: string | null) => z
    .object({
    name: z.string().min(1),
    address: z.string().min(1),
    port: z
        .number()
        .min(1)
        .or(z.string().transform((v) => Number.parseFloat(v))),
    id: z.number().nullable().optional(),
    status: z.enum([
        NodesStatus.healthy.label,
        NodesStatus.unhealthy.label,
        "none",
        NodesStatus.disabled.label,
    ]),
    usage_coefficient: z
        .number()
        .default(1.0)
        .or(z.string().transform((v) => Number.parseFloat(v))),
    connection_backend: z.enum(["grpclib", "grpcio"]).default("grpclib"),
    proxy_url: z
        .string()
        .trim()
        .nullable()
        .optional()
        .refine(
            (v) => !v || validProxyUrl(v),
            { error: () => i18n.t("page.nodes.proxy_url_invalid") },
        )
        .refine(
            (v) => !v || !MASKED.test(v) || v === saved?.trim(),
            { error: () => i18n.t("page.nodes.proxy_url_reenter") },
        ),
    })
    .refine(
        (n) => !n.proxy_url || n.connection_backend === "grpclib",
        {
            error: () => i18n.t("page.nodes.proxy_url_grpcio"),
            path: ["proxy_url"],
        },
    );

export const NodeSchema = nodeSchemaFor();

export type NodeBackendType = {
    name: string;
    backend_type: string;
    version: string;
    running: boolean;
};

export type NodeType = z.infer<typeof NodeSchema> & {
    id: number;
    backends: NodeBackendType[];
    message?: string | null;
    certificate_fingerprint?: string | null;
    refused_fingerprint?: string | null;
};
