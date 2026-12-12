import { useMemo, useSyncExternalStore } from "react";
import screens from "../../../screens.json";

export function useScreenBreakpoint(query: keyof typeof screens): boolean {
    const media = useMemo(() => {
        const list = window.matchMedia(`(min-width: ${screens[query]})`);
        return {
            subscribe(notify: () => void) {
                list.addEventListener("change", notify);
                return () => list.removeEventListener("change", notify);
            },
            matches: () => list.matches,
        };
    }, [query]);
    return useSyncExternalStore(media.subscribe, media.matches);
}
