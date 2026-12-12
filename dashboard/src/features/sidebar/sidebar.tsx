import { Sidebar } from "@marzneshin/common/components";
import { useIsCurrentRoute } from "@marzneshin/common/hooks";
import { useTranslation } from "react-i18next";
import { cn } from "@marzneshin/common/utils";
import { useAuth } from "@marzneshin/modules/auth";
import {
    dashboardNavigationItems,
    type DashboardNavigationKey,
} from "@marzneshin/features/dashboard-navigation";

const adminGroups = {
    Dashboard: ["home", "statistics"],
    Management: ["users"],
} satisfies Record<string, DashboardNavigationKey[]>;

const sudoAdminGroups = {
    Dashboard: adminGroups.Dashboard,
    Management: [...adminGroups.Management, "services", "nodes", "hosts"],
    System: ["admins", "settings"],
} satisfies Record<string, DashboardNavigationKey[]>;

export const DashboardSidebar = ({ collapsed }: { collapsed: boolean }) => {
    const { isSudo } = useAuth();
    const { t } = useTranslation();
    const { isCurrentRouteActive } = useIsCurrentRoute();
    const groups = isSudo() ? sudoAdminGroups : adminGroups;

    return (
        <aside className="size-full py-4  px-4 ">
            <nav className="size-full">
                <Sidebar collapsed={collapsed}>
                    <Sidebar.Body>
                        {Object.entries(groups).map(([group, items]) => (
                            <div className="w-full" key={group}>
                                <Sidebar.Group className="uppercase">{t(group.toLowerCase(), { defaultValue: group })}</Sidebar.Group>
                                {items.map((key) => {
                                    const item = dashboardNavigationItems[key];
                                    return (
                                        <Sidebar.Item
                                            key={key}
                                            {...item}
                                            title={t(key, { defaultValue: item.title })}
                                            variant={isCurrentRouteActive(item.to) ? "active" : "default"}
                                            className={cn("my-2 border-transparent", {
                                                "w-10 h-10": collapsed,
                                            })}
                                        />
                                    );
                                })}
                            </div>
                        ))}
                    </Sidebar.Body>
                </Sidebar>
            </nav>
        </aside>
    );
};
