import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@marzneshin/common/components";
import { lazy, Suspense } from "react";
import { LogContainer } from "../../log";
import { useTranslation } from "react-i18next";
import { type NodeType, useBackendStatsQuery } from "../..";
import type { FC } from "react";

const NodeConfigEditor = lazy(() => import("./node-config-editor").then(
  ({ NodeConfigEditor }) => ({ default: NodeConfigEditor }),
));

export const NodeBackendSetting: FC<{ node: NodeType; backend: string }> = ({
  node,
  backend,
}) => {
  const { t } = useTranslation();
  const nodeBackend = node.backends.find((item) => item.name === backend);
  const { data: backendStats, isError, dataUpdatedAt } = useBackendStatsQuery(node, backend);
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center gap-2 w-full">
        <CardTitle className="capitalize">{backend}</CardTitle>
        {nodeBackend?.version && (
          <Badge className="size-fit">v{nodeBackend.version}</Badge>
        )}
        {isError || !backendStats ? (
          <Badge variant={isError ? "warning" : "disabled"} role="status">
            {isError ? t("statusUnavailable") : t("statusLoading")}
            {isError && dataUpdatedAt > 0 && (
              <span className="ms-2">
                {t("lastChecked")} {new Date(dataUpdatedAt).toLocaleString(document.documentElement.lang)}
              </span>
            )}
          </Badge>
        ) : backendStats.running ? (
          <Badge variant="positive" className="size-fit">
            {t("running")}
          </Badge>
        ) : (
          <Badge variant="destructive" className="size-fit">
            {t("down")}
          </Badge>
        )}
      </CardHeader>
      <CardContent className="p-2 w-full h-1/2 flex flex-col gap-2">
        <Tabs className="my-3 w-full h-full" defaultValue="logs">
          <TabsList className="w-full">
            <TabsTrigger className="w-full" value="logs">
              {t("logs")}
            </TabsTrigger>
            <TabsTrigger className="w-full" value="config">
              {t("config")}
            </TabsTrigger>
          </TabsList>
          <TabsContent value="logs" className="h-full w-full">
            <LogContainer node={node} backend={backend} />
          </TabsContent>
          <TabsContent value="config" className="h-full z-51">
            <Suspense fallback={<div className="h-[50vh] animate-pulse bg-muted" />}>
              <NodeConfigEditor entity={node} backend={backend} />
            </Suspense>
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
};
