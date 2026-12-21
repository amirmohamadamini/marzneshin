import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "./api";
import { NEW, useTemplateDraft } from "./use-template-draft";

vi.mock("./api", async (original) => ({
    ...(await original<typeof import("./api")>()),
    fetchTemplate: vi.fn(),
    fetchBuiltin: vi.fn(),
    createTemplate: vi.fn(),
    updateTemplate: vi.fn(),
}));

const deferred = <T,>() => {
    let resolve!: (value: T) => void;
    let reject!: (error: unknown) => void;
    const promise = new Promise<T>((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
};

const template = (id: number, format: api.TemplateFormat = "xray") => ({
    id,
    name: `T${id}`,
    format,
    is_default: false,
    content: `content of ${id}`,
});

type Pending = ReturnType<typeof deferred<any>>;
let templates: Record<number, Pending[]>;
let builtins: Record<string, Pending[]>;

beforeEach(() => {
    vi.clearAllMocks();
    templates = {};
    builtins = {};
    vi.mocked(api.fetchTemplate).mockImplementation((id) => {
        const d = deferred<any>();
        (templates[id] ??= []).push(d);
        return d.promise;
    });
    vi.mocked(api.fetchBuiltin).mockImplementation((format) => {
        const d = deferred<any>();
        (builtins[format] ??= []).push(d);
        return d.promise;
    });
    vi.mocked(api.updateTemplate).mockResolvedValue(template(0) as any);
    vi.mocked(api.createTemplate).mockResolvedValue(template(0) as any);
});

const resolveTemplate = (id: number, format?: api.TemplateFormat, n = 0) =>
    act(async () => templates[id][n].resolve(template(id, format)));
const resolveBuiltin = (format: string, n = 0) =>
    act(async () =>
        builtins[format][n].resolve({ source: "builtin", content: `builtin ${format}` }),
    );

const setup = (selected: string, format: api.TemplateFormat = "xray") =>
    renderHook(({ format, selected }) => useTemplateDraft(format, selected), {
        initialProps: { format, selected },
    });

describe("useTemplateDraft", () => {
    it("switching A to B with B delayed never saves A's content as B", async () => {
        const hook = setup("1");
        await resolveTemplate(1);
        expect(hook.result.current.draft?.content).toBe("content of 1");
        hook.rerender({ format: "xray", selected: "2" });
        expect(hook.result.current.draft).toBeNull();
        expect(hook.result.current.loading).toBe(true);
        expect(hook.result.current.save()).toBeUndefined();
        hook.result.current.edit({ content: "typed while loading" });
        await resolveTemplate(2);
        expect(hook.result.current.draft?.content).toBe("content of 2");
        await act(async () => {
            hook.result.current.save();
        });
        expect(api.updateTemplate).toHaveBeenCalledTimes(1);
        expect(api.updateTemplate).toHaveBeenCalledWith(2, {
            name: "T2",
            content: "content of 2",
            is_default: false,
        });
    });

    it("ignores an older response that arrives after a newer one", async () => {
        const hook = setup("1");
        hook.rerender({ format: "xray", selected: "2" });
        await resolveTemplate(2);
        await resolveTemplate(1);
        expect(hook.result.current.draft?.key).toBe("xray:2");
        expect(hook.result.current.draft?.content).toBe("content of 2");
        // Back to A: a fresh request, and the old A response is not reused.
        hook.rerender({ format: "xray", selected: "1" });
        expect(hook.result.current.draft).toBeNull();
        await resolveTemplate(1, "xray", 1);
        expect(hook.result.current.draft?.content).toBe("content of 1");
    });

    it("shows a failed load and loads again on retry", async () => {
        const hook = setup("1");
        await act(async () => templates[1][0].reject(new Error("offline")));
        expect(hook.result.current.failed).toBe(true);
        expect(hook.result.current.loading).toBe(false);
        expect(hook.result.current.save()).toBeUndefined();
        act(() => hook.result.current.retry());
        expect(hook.result.current.failed).toBe(false);
        expect(hook.result.current.loading).toBe(true);
        await resolveTemplate(1, "xray", 1);
        expect(hook.result.current.draft?.content).toBe("content of 1");
    });

    it("binds a draft to its format", async () => {
        const hook = setup(NEW, "xray");
        await resolveBuiltin("xray");
        hook.rerender({ format: "clash", selected: NEW });
        expect(hook.result.current.draft).toBeNull();
        expect(hook.result.current.save()).toBeUndefined();
        await resolveBuiltin("clash");
        await act(async () => {
            hook.result.current.save();
        });
        expect(api.createTemplate).toHaveBeenCalledWith({
            name: "",
            format: "clash",
            content: "builtin clash",
            is_default: false,
        });
    });

    it("rejects a template whose format differs from the selection", async () => {
        const hook = setup("3", "clash");
        await resolveTemplate(3, "xray");
        expect(hook.result.current.draft).toBeNull();
        expect(hook.result.current.failed).toBe(true);
    });

    it("drops a late built-in response after an edit or a switch", async () => {
        const hook = setup("1");
        await resolveTemplate(1);
        let result: Promise<boolean> | undefined;
        act(() => {
            result = hook.result.current.loadBuiltin();
        });
        act(() => hook.result.current.edit({ content: "my edit" }));
        await resolveBuiltin("xray");
        await act(async () => {
            await result;
        });
        expect(hook.result.current.draft?.content).toBe("my edit");

        act(() => {
            hook.result.current.loadBuiltin();
        });
        hook.rerender({ format: "xray", selected: "2" });
        await resolveTemplate(2);
        await resolveBuiltin("xray", 1);
        expect(hook.result.current.draft?.content).toBe("content of 2");
        await act(async () => {
            hook.result.current.save();
        });
        expect(api.updateTemplate).toHaveBeenCalledWith(2, {
            name: "T2",
            content: "content of 2",
            is_default: false,
        });
    });

    it("reports a failed built-in load without discarding the draft", async () => {
        const hook = setup("1");
        await resolveTemplate(1);
        let ok: boolean | undefined;
        await act(async () => {
            const pending = hook.result.current.loadBuiltin();
            builtins.xray[0].reject(new Error("offline"));
            ok = await pending;
        });
        expect(ok).toBe(false);
        expect(hook.result.current.failed).toBe(false);
        expect(hook.result.current.draft?.content).toBe("content of 1");
    });

    it("applies a built-in load that is still the newest request", async () => {
        const hook = setup("1");
        await resolveTemplate(1);
        act(() => {
            hook.result.current.loadBuiltin();
        });
        await resolveBuiltin("xray");
        await waitFor(() =>
            expect(hook.result.current.draft?.content).toBe("builtin xray"),
        );
        expect(hook.result.current.draft?.name).toBe("T1");
    });
});
