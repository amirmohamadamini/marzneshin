import {
    Button,
    FormControl,
    FormField,
    FormItem,
    Input,
    SortableItem,
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
    DeleteConfirmation
} from "@marzneshin/common/components";
import { SortableDragHandle } from "@marzneshin/common/components/ui/sortable/drag-handle";
import { useTranslation } from "react-i18next";
import { useDialog } from "@marzneshin/common/hooks";
import {
    Schema
} from "./schema"
import {
    useFormContext,
    FieldArrayWithId,
    UseFieldArrayRemove
} from "react-hook-form";
import { RuleOptions, templateFormatOf } from "./rule-options"
import { DragHandleDots2Icon, TrashIcon } from "@radix-ui/react-icons"

interface RuleItemProps {
    index: number;
    field: FieldArrayWithId<Schema, "rules">;
    onRemove: UseFieldArrayRemove;
}

export const RuleItem = ({ index, field, onRemove: remove }: RuleItemProps) => {
    const { t } = useTranslation();
    const form = useFormContext();
    // A template and an Xray format only fit the result they were set for.
    const handleResultChange = (previous: string, next: string) => {
        if (templateFormatOf(previous) !== templateFormatOf(next))
            form.setValue(`rules.${index}.template_id`, null, { shouldDirty: true });
        if (next !== "xray")
            form.setValue(`rules.${index}.xray_format`, "classic", { shouldDirty: true });
    };
    const [deleteDialogOpen, setDeleteDialogOpen] = useDialog(false);

    return (
        <>
            <DeleteConfirmation
                open={deleteDialogOpen}
                onOpenChange={setDeleteDialogOpen}
                action={() => remove(index)}
            />
            <SortableItem key={field.id} value={field.id} asChild>
                <div className="grid grid-cols-[2fr,1.3fr,0.25fr,0.25fr] items-center justify-start gap-2 my-2">
                    <FormField
                        control={form.control}
                        name={`rules.${index}.pattern`}
                        render={({ field }) => (
                            <FormItem>
                                <FormControl>
                                    <div>
                                        <Input dir="ltr" aria-label={`${t("pattern")} ${index + 1}`} className="h-8" {...field} />
                                    </div>
                                </FormControl>
                            </FormItem>
                        )}
                    />
                    <FormField
                        control={form.control}
                        name={`rules.${index}.result`}
                        render={({ field }) => (
                            <FormItem>
                                <Select
                                    onValueChange={(next) => {
                                        handleResultChange(field.value, next);
                                        field.onChange(next);
                                    }}
                                    defaultValue={field.value}>
                                    <FormControl>
                                        <div>
                                            <SelectTrigger aria-label={`${t("result")} ${index + 1}`} className="h-8 p-2">
                                                <SelectValue />
                                            </SelectTrigger>
                                        </div>
                                    </FormControl>
                                    <SelectContent>
                                        <SelectItem value="xray">xray</SelectItem>
                                        <SelectItem value="sing-box">sing-box</SelectItem>
                                        <SelectItem value="clash">clash</SelectItem>
                                        <SelectItem value="clash-meta">clash-meta</SelectItem>
                                        <SelectItem value="block">block</SelectItem>
                                        <SelectItem value="template">template</SelectItem>
                                        <SelectItem value="base64-links">base64-links</SelectItem>
                                        <SelectItem value="links">links</SelectItem>
                                    </SelectContent>
                                </Select>
                            </FormItem>
                        )}
                    />
                    <SortableDragHandle
                        type="button"
                        aria-label={t("moveRule", { number: index + 1 })}
                        variant="outline"
                        size="icon"
                        className="size-8 shrink-0"
                    >
                        <DragHandleDots2Icon
                            className="size-4"
                            aria-hidden="true"
                        />
                    </SortableDragHandle>
                    <Button
                        type="button"
                        variant="outline"
                        size="icon"
                        className="size-8 shrink-0"
                        onClick={() => setDeleteDialogOpen(true)}
                    >
                        <TrashIcon
                            className="size-4 text-destructive"
                            aria-hidden="true"
                        />
                        <span className="sr-only">{t("removeRule", { number: index + 1 })}</span>
                    </Button>
                    <RuleOptions index={index} />
                </div>
            </SortableItem>
        </>
    )
}
