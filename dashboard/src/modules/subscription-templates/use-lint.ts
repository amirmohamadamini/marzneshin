import { useEffect, useState } from "react";
import { type LintIssue, type LintResult } from "./api";

/** Run a lint check shortly after the input stops changing. */
export const useDebouncedLint = <T,>(
    input: T,
    check: (input: T) => Promise<LintResult>,
    enabled = true,
    delay = 400,
) => {
    const [issues, setIssues] = useState<LintIssue[]>([]);
    const [valid, setValid] = useState(true);
    const [checking, setChecking] = useState(false);

    useEffect(() => {
        if (!enabled) {
            setIssues([]);
            setValid(true);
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
                })
                .catch(() => undefined)
                .finally(() => !cancelled && setChecking(false));
        }, delay);
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [JSON.stringify(input), enabled]);

    return { issues, valid, checking };
};
