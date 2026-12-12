import { dashboardGroups, dashboardNavigationItems } from "../dashboard-navigation";

const creationPages = ["users", "services", "nodes", "admins"] as const;

export function commandGroups(sudo: boolean) {
    const keys = Object.values(dashboardGroups(sudo)).flat();
    const pages = keys.map((label) => ({ label, ...dashboardNavigationItems[label] }));
    const actions = creationPages.filter((key) => keys.includes(key)).map((key) => ({
        label: `page.${key}.dialogs.creation.title`,
        to: `${dashboardNavigationItems[key].to}/create` as const,
        icon: dashboardNavigationItems[key].icon,
    }));

    return [
        { group: "pages", items: pages.filter(({ label }) => label !== "settings") },
        { group: "actions", items: actions },
        { group: "settings", items: pages.filter(({ label }) => label === "settings") },
    ].filter(({ items }) => items.length);
}
