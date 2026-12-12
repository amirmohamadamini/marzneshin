import type { AppRouterPaths } from "@marzneshin/common/types";
import {
    BarChart3,
    Box,
    Home,
    Server,
    ServerCog,
    Settings,
    ShieldCheck,
    UsersIcon,
} from "lucide-react";
import type { ReactElement } from "react";

export const dashboardNavigationItems = {
    home: {
        title: "Home",
        to: "/",
        icon: <Home />,
    },
    statistics: {
        title: "Statistics",
        to: "/statistics",
        icon: <BarChart3 />,
    },
    users: {
        title: "Users",
        to: "/users",
        icon: <UsersIcon />,
    },
    services: {
        title: "Services",
        to: "/services",
        icon: <Server />,
    },
    nodes: {
        title: "Nodes",
        to: "/nodes",
        icon: <Box />,
    },
    hosts: {
        title: "Hosts",
        to: "/hosts",
        icon: <ServerCog />,
    },
    admins: {
        title: "Admins",
        to: "/admins",
        icon: <ShieldCheck />,
    },
    settings: {
        title: "Settings",
        to: "/settings",
        icon: <Settings />,
    },
} satisfies Record<string, { title: string; to: AppRouterPaths; icon: ReactElement }>;

export type DashboardNavigationKey = keyof typeof dashboardNavigationItems;

const adminGroups = {
    Dashboard: ["home", "statistics"],
    Management: ["users"],
} satisfies Record<string, DashboardNavigationKey[]>;

const sudoAdminGroups = {
    Dashboard: adminGroups.Dashboard,
    Management: [...adminGroups.Management, "services", "nodes", "hosts"],
    System: ["admins", "settings"],
} satisfies Record<string, DashboardNavigationKey[]>;

export function dashboardGroups(sudo: boolean) {
    return sudo ? sudoAdminGroups : adminGroups;
}
