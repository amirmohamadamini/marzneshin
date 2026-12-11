import { Navigate, useRouteContext } from "@tanstack/react-router";
import type { FC, PropsWithChildren } from "react";

export const SudoRoute: FC<PropsWithChildren> = ({ children }) => {
    const { isSudo } = useRouteContext({ from: "/_dashboard" });
    return isSudo ? children : <Navigate to="/login" />;
};

