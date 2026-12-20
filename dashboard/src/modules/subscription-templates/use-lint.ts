import { useEffect, useState } from "react";
import { type LintIssue, type LintResult } from "./api";

/**
 * Run a lint check shortly after the input stops changing. `passed` is true
 * only when the newest input itself was checked and found valid.
 */
export const useDebouncedLint = <T,>(
    input: T,
    check: (input: T) => Promise<LintResult>,
    enabled = true,
    delay = 400,
) => {
    const [issues, setIssues] = useState<LintIssue[]>([]);
    const [valid, setValid] = useState(true);
    const [checking, setChecking] = useState(false);
    const [checked, setChecked] = useState<string | null>(null);
    const current = JSON.stringify(input);

    useEffect(() => {
        if (!enabled) {
            setIssues([]);
            setValid(true);
            setChecked(null);
            return;
        }
        let cancelled = false;
        setChecking(true);
        const timer = setTimeout(() => {
            check(input)
                .then((result) => {
                    if (cancelled) return;
                    setIssues(result.issues);
                    setValid(result.valid);
                    setChecked(current);
                })
                .catch(() => undefined)
                .finally(() => !cancelled && setChecking(false));
        }, delay);
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [current, enabled]);

    const passed = enabled && !checking && valid && checked === current;
    return { issues, valid, checking, passed };
};
