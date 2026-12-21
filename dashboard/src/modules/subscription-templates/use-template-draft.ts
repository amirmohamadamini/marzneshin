import { useCallback, useEffect, useRef, useState } from "react";
import {
    createTemplate,
    fetchBuiltin,
    fetchTemplate,
    type Template,
    type TemplateFormat,
    updateTemplate,
} from "./api";

export const NEW = "new";

export type Fields = {
    name: string;
    isDefault: boolean;
    content: string;
};

export type Draft = Fields & {
    /** The format and selection this draft was loaded for. */
    key: string;
    /** The stored values: as loaded, or as the last save returned them. */
    base: Fields;
};

const fieldsOf = (tpl: Template): Fields => ({
    name: tpl.name,
    isDefault: tpl.is_default,
    content: tpl.content,
});

/**
 * The editable template for one format and selection.
 *
 * Every load is tagged with the selection it was made for and a request
 * number. A response is used only if it still matches both, so a slow
 * response for an earlier template, an earlier format or an earlier
 * "Load built-in" click never replaces what the user sees or edits. A
 * content edit also invalidates pending loads. Saving uses only a draft
 * that was loaded for the current selection.
 *
 * Saving an existing template sends only the fields changed since it was
 * loaded or last saved, so a save here never undoes what another tab or
 * admin changed in the fields this one left alone (such as the default).
 */
export const useTemplateDraft = (format: TemplateFormat, selected: string) => {
    const key = `${format}:${selected}`;
    const [draft, setDraft] = useState<Draft | null>(null);
    const [failed, setFailed] = useState<string | null>(null);
    const request = useRef(0);
    const keyRef = useRef(key);
    keyRef.current = key;
    const current = draft?.key === key ? draft : null;

    /** Apply a response only while it is the newest one for this key. */
    const track = <T,>(
        promise: Promise<T>,
        apply: (value: T) => void,
        fail: () => void,
    ) => {
        const id = ++request.current;
        const forKey = key;
        const fresh = () =>
            id === request.current && forKey === keyRef.current;
        return promise.then(
            (value) => {
                if (fresh()) apply(value);
            },
            () => {
                if (fresh()) fail();
            },
        );
    };

    const load = useCallback(() => {
        setFailed(null);
        // Forget the previous draft, so going back to an earlier selection
        // waits for its own fresh copy instead of showing old edits.
        setDraft(null);
        if (selected === NEW) {
            track(
                fetchBuiltin(format),
                (builtin) =>
                {
                    const fields = {
                        name: "",
                        isDefault: false,
                        content: builtin.content,
                    };
                    setDraft({ key, ...fields, base: fields });
                },
                () => setFailed(key),
            );
            return;
        }
        track(
            fetchTemplate(Number(selected)),
            (tpl: Template) => {
                if (tpl.format !== format) return setFailed(key);
                setDraft({ key, ...fieldsOf(tpl), base: fieldsOf(tpl) });
            },
            () => setFailed(key),
        );
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [key]);

    useEffect(load, [load]);

    /**
     * Replace the content of the current draft with the built-in one.
     * Resolves to false when the request failed and is still the newest.
     */
    const loadBuiltin = async () => {
        if (!current) return true;
        let ok = true;
        await track(
            fetchBuiltin(format),
            (builtin) =>
                setDraft((d) =>
                    d?.key === key ? { ...d, content: builtin.content } : d,
                ),
            () => {
                ok = false;
            },
        );
        return ok;
    };

    const edit = (change: Partial<Fields>) => {
        if (!current) return;
        // A newer edit wins over any load still on its way.
        if (change.content !== undefined) request.current++;
        setDraft((d) => (d?.key === key ? { ...d, ...change } : d));
    };

    const save = (): Promise<Template> | undefined => {
        if (!current) return undefined;
        const { name, content, isDefault, base } = current;
        if (selected === NEW)
            return createTemplate({
                name,
                format,
                content,
                is_default: isDefault,
            });
        const forKey = key;
        return updateTemplate(Number(selected), {
            ...(name !== base.name && { name }),
            ...(content !== base.content && { content }),
            ...(isDefault !== base.isDefault && { is_default: isDefault }),
        }).then((tpl) => {
            // The stored values become the new base. A field left as it was
            // when this save started takes the stored value (which may come
            // from another tab); a field edited since keeps the newer edit.
            const stored = fieldsOf(tpl);
            const pick = <K extends keyof Fields>(d: Draft, k: K) =>
                d[k] === current[k] ? stored[k] : d[k];
            setDraft((d) =>
                d?.key === forKey
                    ? {
                          key: forKey,
                          base: stored,
                          name: pick(d, "name"),
                          isDefault: pick(d, "isDefault"),
                          content: pick(d, "content"),
                      }
                    : d,
            );
            return tpl;
        });
    };

    return {
        draft: current,
        loading: !current && failed !== key,
        failed: failed === key,
        retry: load,
        loadBuiltin,
        edit,
        save,
    };
};
