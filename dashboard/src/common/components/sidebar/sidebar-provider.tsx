import { createContext, useContext } from "react";

export const SidebarCollapsedContext = createContext<boolean | null>(null);

export const useSidebarCollapsed = () => {
    const collapsed = useContext(SidebarCollapsedContext);
    if (collapsed === null) {
        throw new Error("Sidebar.* component must be rendered as child of Sidebar");
    }
    return collapsed;
};
