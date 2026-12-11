import { createLazyFileRoute } from "@tanstack/react-router";
import { StatisticsPage } from "@marzneshin/features/statistics";

export const Route = createLazyFileRoute("/_dashboard/statistics")({
    component: StatisticsPage,
});
