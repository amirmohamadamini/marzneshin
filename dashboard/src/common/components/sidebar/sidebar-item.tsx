import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import type { AppRouterPaths } from "@marzneshin/common/types";
import { cn } from "@marzneshin/common/utils";
import { type VariantProps, cva } from "class-variance-authority";
import { useSidebarCollapsed } from "./sidebar-provider";

const sidebarItemVariants = cva("w-full rounded-lg border p-2", {
    variants: {
        variant: {
            default: "bg-primary-foreground text-primary hover:bg-accent",
            active: "bg-primary text-primary-foreground",
        },
    },
});

interface SidebarItemProps extends VariantProps<typeof sidebarItemVariants> {
    title: string;
    to: AppRouterPaths;
    icon: ReactNode;
    className?: string;
}

export const SidebarItem = ({
    title,
    to,
    icon,
    className,
    variant,
}: SidebarItemProps) => {
    const collapsed = useSidebarCollapsed();
    return (
        <li className={cn(sidebarItemVariants({ variant, className }))}>
            <Link
                to={to}
                aria-label={collapsed ? title : undefined}
                className={cn("flex flex-row items-center justify-center", {
                    "-justify-center gap-2": !collapsed,
                })}
            >
                {icon}
                {!collapsed && title}
            </Link>
        </li>
    );
};
