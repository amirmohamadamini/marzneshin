import { useLayoutEffect, useState } from "react";
import { useTranslation } from "react-i18next";

// Keep this outside the router: a failed lazy route can replace its entire subtree.
export function AssetRecovery() {
    const { t } = useTranslation();
    const [failed, setFailed] = useState(false);

    useLayoutEffect(() => {
        const show = () => setFailed(true);
        window.addEventListener("vite:preloadError", show);
        return () => window.removeEventListener("vite:preloadError", show);
    }, []);

    if (!failed) return null;
    return (
        <div role="alert" className="fixed inset-x-3 top-3 z-[100] mx-auto flex max-w-lg flex-wrap items-center gap-3 rounded-lg border bg-background p-4 text-sm text-foreground shadow-lg">
            <p className="flex-1 basis-56">{t("dashboardReload")}</p>
            <button type="button" className="rounded-md bg-primary px-3 py-2 text-primary-foreground"
                onClick={() => window.location.reload()}>
                {t("reloadPanel")}
            </button>
            <button type="button" className="size-9" aria-label={t("close")} onClick={() => setFailed(false)}>×</button>
        </div>
    );
}
