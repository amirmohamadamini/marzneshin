import { useMediaQuery } from "@uidotdev/usehooks";
import screens from "../../../screens.json";

export function useScreenBreakpoint(query: keyof typeof screens): boolean {
    return useMediaQuery(`(min-width: ${screens[query]})`);
}
