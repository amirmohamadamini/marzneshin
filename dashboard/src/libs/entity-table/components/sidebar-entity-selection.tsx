import {
    ToggleGroup, ToggleGroupItem,
    ScrollArea, Button,
} from "@marzneshin/common/components";
import { useScreenBreakpoint } from "@marzneshin/common/hooks";
import { cn } from "@marzneshin/common/utils";
import {
    SidebarEntityCard,
} from "@marzneshin/libs/entity-table/components";
import {
    useEntityTableContext,
    useSidebarEntityTableContext
} from "@marzneshin/libs/entity-table/contexts";
import { useTranslation } from "react-i18next";

export const SidebarEntitySelection = () => {
    const {
        sidebarEntityId,
        sidebarEntities,
        setSidebarEntityId,
        sidebarCardProps,
    } = useSidebarEntityTableContext()
    const { table } = useEntityTableContext()
    const isDesktop = useScreenBreakpoint("md");

    const scrollBarHeight = (table.getState().pagination.pageSize <= 10 && isDesktop) ? "max-h-[45rem]" : "max-h-[20rem]"
    const { t } = useTranslation();

    function selectInbound(id?: string) {
        table.setPageIndex(0);
        setSidebarEntityId(id);
    }

    return (
        <div className="w-full">
            <div className="hstack h-12 border-b px-4 justify-between items-center text-sm text-muted-foreground">
                {t("inbounds")}
                <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="p-1"
                    onClick={() => selectInbound()}
                >
                    {t("deselect")}
                </Button>
            </div>
            <ToggleGroup
                type="single"
                aria-label={t("inbounds")}
                onValueChange={(value) => selectInbound(value || undefined)}
                value={sidebarEntityId ?? ""}
            >
                <ScrollArea className={cn("flex flex-col justify-start p-1 gap-3 h-full w-full", scrollBarHeight)}>
                    {sidebarEntities.map((entity: any) => (
                        <ToggleGroupItem
                            className="px-0 w-full h-auto"
                            value={String(entity.id)}
                            key={entity.id}
                        >
                            <SidebarEntityCard
                                {...sidebarCardProps}
                                entity={entity}
                                checked={sidebarEntityId === String(entity.id)}
                            />
                        </ToggleGroupItem>
                    ))}
                </ScrollArea>
            </ToggleGroup>
        </div>
    )
}
