import { zodResolver } from "@hookform/resolvers/zod";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { FormProvider, useForm } from "react-hook-form";
import { expect, it, vi } from "vitest";
import { RuleOptions, templateFormatOf } from "./rule-options";
import { type Schema, schema } from "./schema";

vi.mock("react-i18next", () => ({
    useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("@marzneshin/modules/subscription-templates/api", () => ({
    useTemplatesQuery: () => ({
        data: [
            { id: 1, name: "X", format: "xray" },
            { id: 2, name: "C", format: "clash" },
        ],
    }),
}));

const key = "page.settings.subscription-settings";

const setup = (rule: Partial<Schema["rules"][number]>) => {
    const submit = vi.fn();
    const Harness = () => {
        const form = useForm<any, unknown, Schema>({
            resolver: zodResolver(schema),
            defaultValues: {
                rules: [{ pattern: "^v2rayNG/", result: "xray", ...rule }],
                shuffle_configs: false,
                placeholder_if_disabled: true,
                placeholder_remark: "disabled",
            },
        });
        return (
            <FormProvider {...form}>
                <form onSubmit={form.handleSubmit((data) => submit(data.rules[0]))}>
                    <RuleOptions index={0} />
                    <button type="submit">save</button>
                </form>
            </FormProvider>
        );
    };
    render(<Harness />);
    return submit;
};
const change = (name: string, value: string) =>
    fireEvent.change(screen.getByLabelText(`${key}.${name} 1`), { target: { value } });
const save = () => act(async () => void fireEvent.click(screen.getByText("save")));

it("submits the version, template and format", async () => {
    const submit = setup({});
    expect(screen.queryByText("C")).toBeNull();
    change("min-version", " 2.4.8 ");
    change("rule-template", "1");
    change("xray-format", "flat");
    await save();
    expect(submit).toHaveBeenCalledWith({
        pattern: "^v2rayNG/",
        result: "xray",
        min_version: "2.4.8",
        template_id: 1,
        xray_format: "flat",
    });
});

it("sends null for a cleared version and refuses a bad one", async () => {
    const submit = setup({ min_version: "2" });
    change("min-version", "2.x");
    await save();
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(`${key}.invalid-version`);
    change("min-version", "");
    await save();
    expect(submit.mock.calls[0][0].min_version).toBeNull();
});

it("shows only the options that fit the result", () => {
    setup({ result: "clash-meta", template_id: 9 });
    expect(screen.getByText("C")).toBeInTheDocument();
    expect(screen.getByText(`${key}.missing-template`)).toBeInTheDocument();
    expect(screen.queryByLabelText(`${key}.xray-format 1`)).toBeNull();
    expect(templateFormatOf("clash")).toBe("clash");
    expect(templateFormatOf("links")).toBeNull();
});
