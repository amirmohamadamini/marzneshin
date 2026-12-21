/** The panel's own message for a failed request, else the error message. */
export const errorDetail = (error: Error): string => {
    const detail = (error as Error & { data?: { detail?: unknown } }).data
        ?.detail;
    return typeof detail === "string" ? detail : error.message;
};
