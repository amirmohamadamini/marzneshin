import { Button } from "@marzneshin/common/components";
import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";
import { useIsCurrentRoute } from "@marzneshin/common/hooks";
import { cn } from "@marzneshin/common/utils";
import {
    dashboardNavigationItems,
    type DashboardNavigationKey,
} from "@marzneshin/features/dashboard-navigation";

const adminItems: DashboardNavigationKey[] = ["users", "home", "statistics"];
const sudoAdminItems: DashboardNavigationKey[] = ["users", "services", "home", "statistics", "nodes", "hosts"];

export const DashboardBottomMenu = ({ variant = "admin" }: { variant: "sudo-admin" | "admin" }) => {
    const { t } = useTranslation();
    const { isCurrentRouteActive } = useIsCurrentRoute();
    const items = variant === "sudo-admin" ? sudoAdminItems : adminItems;
    return (
        <nav className={cn("grid w-full items-center", variant === "admin" ? "grid-cols-3" : "grid-cols-6")}>
            {items.map((key) => {
                const { title, icon, to } = dashboardNavigationItems[key];
                return (
                    <Button
                        key={key}
                        asChild
                        variant={isCurrentRouteActive(to) ? "default" : "ghost"}
                        className="flex h-14 w-full min-w-0 flex-col gap-1 px-0 text-[10px] sm:text-xs"
                    >
                        <Link to={to}>
                            {icon}
                            <span className="max-w-full truncate">{t(key, { defaultValue: title })}</span>
                        </Link>
                    </Button>
                );
            })}
        </nav>
    )
}

