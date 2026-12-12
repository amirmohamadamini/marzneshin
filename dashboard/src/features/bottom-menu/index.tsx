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
                const label = t(key, { defaultValue: title });
                return (
                    <Button
                        key={key}
                        asChild
                        variant={isCurrentRouteActive(to) ? "default" : "ghost"}
                        className="flex h-14 w-full min-w-0 flex-col gap-1 px-0 text-[11px] min-[380px]:text-xs"
                    >
                        <Link to={to} aria-label={label}>
                            {icon}
                            {key === "statistics" && variant === "sudo-admin" ? (
                                <>
                                    <span className="min-[380px]:hidden">{t("statsShort")}</span>
                                    <span className="hidden max-w-full truncate min-[380px]:block">{label}</span>
                                </>
                            ) : <span className="max-w-full truncate">{label}</span>}
                        </Link>
                    </Button>
                );
            })}
        </nav>
    )
}

