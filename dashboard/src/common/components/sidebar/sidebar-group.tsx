
import { FC, PropsWithChildren } from "react"
import { Label } from "@marzneshin/common/components"
import { cn } from "@marzneshin/common/utils"
import { useSidebarCollapsed } from "./sidebar-provider";

export interface SidebarGroupProps
    extends PropsWithChildren {
    className: string
}

export const SidebarGroup: FC<SidebarGroupProps> = ({ children, className }) => {
    const collapsed = useSidebarCollapsed();

    if (!collapsed)
        return (
            <Label className={cn(className, "text-gray-500 font-header")}>
                {children}
            </Label>
        )
}
