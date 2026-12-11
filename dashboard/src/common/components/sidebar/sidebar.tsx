import type { ComponentPropsWithoutRef } from "react";
import { SidebarCollapsedContext } from "./sidebar-provider";
import { cn } from "@marzneshin/common/utils";
import { SidebarBody } from "./sidebar-body";
import { SidebarItem } from "./sidebar-item";
import { SidebarGroup } from "./sidebar-group";

interface SidebarProps extends ComponentPropsWithoutRef<"div"> {
    collapsed: boolean;
}

export const Sidebar = ({
    collapsed,
    className,
    children,
    ...props
}: SidebarProps) => {
    return (
        <SidebarCollapsedContext.Provider value={collapsed}>
            <div className={cn("flex flex-col justify-between h-full w-full", className)} {...props}>
                {children}
            </div>
        </SidebarCollapsedContext.Provider>
    );
};

Sidebar.Body = SidebarBody;
Sidebar.Item = SidebarItem;
Sidebar.Group = SidebarGroup;
