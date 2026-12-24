import {
    FormControl,
    FormField,
    FormItem,
    FormLabel,
    Input,
} from "@marzneshin/common/components";
import {
    type TemplateFormat,
    useTemplatesQuery,
} from "@marzneshin/modules/subscription-templates/api";
import { useFormContext, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import type { Schema } from "./schema";

const selectStyle = "block h-8 w-full truncate rounded-md border bg-background py-0 pl-2 pr-8 text-sm";

/** The template format a rule result is built from, if it uses one. */
export const templateFormatOf = (result: string): TemplateFormat | null => {
    if (result === "xray" || result === "sing-box") return result;
    return result === "clash" || result === "clash-meta" ? "clash" : null;
};

/** The optional part of a rule: version floor, template and Xray format. */
export const RuleOptions = ({ index }: { index: number }) => {
    const { t } = useTranslation();
    const form = useFormContext<Schema>();
    const result = useWatch({ control: form.control, name: `rules.${index}.result` });
    const { data: templates } = useTemplatesQuery();
    const format = templateFormatOf(result);
    const choices = templates.filter((tpl) => tpl.format === format);
    const label = (key: string) => t(`page.settings.subscription-settings.${key}`);
    const error = form.formState.errors.rules?.[index]?.min_version?.message;

    return (
        <div className="col-span-full grid gap-2 pb-2 sm:grid-cols-3">
            <FormField
                control={form.control}
                name={`rules.${index}.min_version`}
                render={({ field }) => (
                    <FormItem className="space-y-1">
                        <FormLabel className="text-xs text-muted-foreground">
                            {label("min-version")}
                        </FormLabel>
                        <FormControl>
                            <Input
                                dir="ltr"
                                className="h-8"
                                aria-label={`${label("min-version")} ${index + 1}`}
                                placeholder={label("any-version")}
                                {...field}
                                value={field.value ?? ""}
                            />
                        </FormControl>
                        {error && (
                            <p role="alert" className="text-xs text-destructive">
                                {t(error)}
                            </p>
                        )}
                    </FormItem>
                )}
            />
            {format && (
                <FormField
                    control={form.control}
                    name={`rules.${index}.template_id`}
                    render={({ field }) => (
                        <FormItem className="space-y-1">
                            <FormLabel className="text-xs text-muted-foreground">
                                {label("rule-template")}
                            </FormLabel>
                            <FormControl>
                                <select
                                    className={selectStyle}
                                    aria-label={`${label("rule-template")} ${index + 1}`}
                                    name={field.name}
                                    ref={field.ref}
                                    onBlur={field.onBlur}
                                    value={field.value ?? ""}
                                    onChange={(e) =>
                                        field.onChange(
                                            e.target.value ? Number(e.target.value) : null,
                                        )
                                    }
                                >
                                    <option value="">{label("usual-template")}</option>
                                    {field.value != null &&
                                        !choices.some((tpl) => tpl.id === field.value) && (
                                            <option value={field.value}>
                                                {label("missing-template")}
                                            </option>
                                        )}
                                    {choices.map((tpl) => (
                                        <option key={tpl.id} value={tpl.id}>
                                            {tpl.name}
                                        </option>
                                    ))}
                                </select>
                            </FormControl>
                        </FormItem>
                    )}
                />
            )}
            {result === "xray" && (
                <FormField
                    control={form.control}
                    name={`rules.${index}.xray_format`}
                    render={({ field }) => (
                        <FormItem className="space-y-1">
                            <FormLabel className="text-xs text-muted-foreground">
                                {label("xray-format")}
                            </FormLabel>
                            <FormControl>
                                <select
                                    className={selectStyle}
                                    aria-label={`${label("xray-format")} ${index + 1}`}
                                    {...field}
                                    value={field.value ?? "classic"}
                                >
                                    <option value="classic">{label("xray-classic")}</option>
                                    <option value="flat">{label("xray-flat")}</option>
                                </select>
                            </FormControl>
                        </FormItem>
                    )}
                />
            )}
        </div>
    );
};
