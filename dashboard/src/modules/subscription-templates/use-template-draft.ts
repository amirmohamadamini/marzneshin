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
    /** The visit (one load of one selection) this draft belongs to. */
    visit: number;
    /** The stored values: as loaded, or as the last save returned them. */
    base: Fields;
};

/** A save in flight, bound to the visit it was started from. */
export type Saving = {
    request: Promise<Template>;
    /**
     * Apply the stored template to the draft if the visit is still open,
     * keeping edits made since the save started. A created template takes
     * the draft over, so the caller can select its ID without a reload.
     * Returns whether the visit was still open.
     */
    settle: (stored: Template) => boolean;
    /** Whether the visit this save started from is still open. */
    isCurrent: () => boolean;
};

const fieldsOf = (tpl: Template): Fields => ({
    name: tpl.name,
    isDefault: tpl.is_default,
    content: tpl.content,
});

/**
 * The editable template for one format and selection.
 *
 * Each selection is opened as a new visit: going to B and back to A, or
 * from New to B and back to New, starts a fresh visit with its own copy.
 * Every load is tagged with its visit and a request number, and a response
 * is used only if it still matches both, so a slow response for an earlier
 * template, format, visit or "Load built-in" click never replaces what the
 * user sees or edits. A content edit also invalidates pending loads.
 * Saving uses only a draft that was loaded for the current selection.
 *
 * Saving an existing template sends only the fields changed since it was
 * loaded or last saved, so a save here never undoes what another tab or
 * admin changed in the fields this one left alone (such as the default).
 * A create that finishes moves the open draft to the created ID, keeping
 * anything typed or loaded since the user pressed Save.
 */
export const useTemplateDraft = (format: TemplateFormat, selected: string) => {
    const key = `${format}:${selected}`;
    const [draft, setDraft] = useState<Draft | null>(null);
    const [failed, setFailed] = useState<string | null>(null);
    const request = useRef(0);
    const keyRef = useRef(key);
    keyRef.current = key;
    // The open visit and the key it belongs to (a create moves it).
    const visit = useRef({ id: 0, key });
    // A key a create moved the draft to: selecting it must not reload.
    const adopted = useRef<string | null>(null);
    const current = draft?.key === key ? draft : null;

    const open = (id: number) =>
        visit.current.id === id && visit.current.key === keyRef.current;

    /** Apply a response only while it is the newest one for this visit. */
    const track = <T,>(
        promise: Promise<T>,
        apply: (value: T) => void,
        fail: () => void,
    ) => {
        const id = ++request.current;
        const forVisit = visit.current.id;
        const fresh = () => id === request.current && open(forVisit);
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
        if (adopted.current === key) {
            // The created template is already open with the user's edits.
            adopted.current = null;
            return;
        }
        adopted.current = null;
        const id = visit.current.id + 1;
        visit.current = { id, key };
        setFailed(null);
        // Forget the previous draft, so going back to an earlier selection
        // waits for its own fresh copy instead of showing old edits.
        setDraft(null);
        if (selected === NEW) {
            track(
                fetchBuiltin(format),
                (builtin) => {
                    const fields = {
                        name: "",
                        isDefault: false,
                        content: builtin.content,
                    };
                    setDraft({ key, visit: id, ...fields, base: fields });
                },
                () => setFailed(key),
            );
            return;
        }
        track(
            fetchTemplate(Number(selected)),
            (tpl: Template) => {
                if (tpl.format !== format) return setFailed(key);
                setDraft({
                    key,
                    visit: id,
                    ...fieldsOf(tpl),
                    base: fieldsOf(tpl),
                });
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
        const forVisit = current.visit;
        let ok = true;
        await track(
            fetchBuiltin(format),
            (builtin) =>
                setDraft((d) =>
                    d?.visit === forVisit
                        ? { ...d, content: builtin.content }
                        : d,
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

    /** A check that the visit open now is still open later. */
    const stamp = () => {
        const id = visit.current.id;
        return () => open(id);
    };

    const save = (): Saving | undefined => {
        if (!current) return undefined;
        const sent = current;
        const { name, content, isDefault, base } = sent;
        const creating = selected === NEW;
        const isCurrent = stamp();
        const request = creating
            ? createTemplate({ name, format, content, is_default: isDefault })
            : updateTemplate(Number(selected), {
                  ...(name !== base.name && { name }),
                  ...(content !== base.content && { content }),
                  ...(isDefault !== base.isDefault && {
                      is_default: isDefault,
                  }),
              });
        const settle = (tpl: Template) => {
            if (!isCurrent()) return false;
            const toKey = creating ? `${format}:${tpl.id}` : sent.key;
            if (creating) {
                visit.current = { id: sent.visit, key: toKey };
                adopted.current = toKey;
            }
            // The stored values become the new base. A field left as it was
            // when this save started takes the stored value (which may come
            // from another tab); a field edited since keeps the newer edit.
            const stored = fieldsOf(tpl);
            const pick = <K extends keyof Fields>(d: Draft, k: K) =>
                d[k] === sent[k] ? stored[k] : d[k];
            setDraft((d) =>
                d?.visit === sent.visit
                    ? {
                          key: toKey,
                          visit: d.visit,
                          base: stored,
                          name: pick(d, "name"),
                          isDefault: pick(d, "isDefault"),
                          content: pick(d, "content"),
                      }
                    : d,
            );
            return true;
        };
        return { request, settle, isCurrent };
    };

    return {
        draft: current,
        loading: !current && failed !== key,
        failed: failed === key,
        retry: load,
        loadBuiltin,
        edit,
        save,
        stamp,
    };
};
