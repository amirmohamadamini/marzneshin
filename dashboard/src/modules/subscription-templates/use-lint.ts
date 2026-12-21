import { useEffect, useState } from "react";
import { type LintIssue, type LintResult } from "./api";

/**
 * Run a lint check shortly after the input stops changing. `passed` is true
 * only when the newest input itself was checked and found valid. `failed`
 * says the check could not run; `retry` runs it again.
 */
export const useDebouncedLint = <T,>(
    input: T,
    check: (input: T) => Promise<LintResult>,
    enabled = true,
    delay = 400,
) => {
    const [issues, setIssues] = useState<LintIssue[]>([]);
    const [passedFor, setPassedFor] = useState<string | null>(null);
    const [failed, setFailed] = useState(false);
    const [attempt, setAttempt] = useState(0);
    const current = JSON.stringify(input);

    useEffect(() => {
        setPassedFor(null);
        setFailed(false);
        if (!enabled) {
            setIssues([]);
            return;
        }
        let cancelled = false;
        const timer = setTimeout(() => {
            check(input).then(
                (result) => {
                    if (cancelled) return;
                    setIssues(result.issues);
                    if (result.valid) setPassedFor(current);
                },
                () => !cancelled && setFailed(true),
            );
        }, delay);
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [current, enabled, attempt]);

    return {
        issues,
        passed: enabled && passedFor === current,
        failed,
        retry: () => setAttempt((n) => n + 1),
    };
};
