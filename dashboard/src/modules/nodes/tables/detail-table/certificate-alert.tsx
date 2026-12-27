import type { FC } from "react";
import { useTranslation } from "react-i18next";
import {
    Alert,
    AlertDescription,
    AlertTitle,
    Button,
} from "@marzneshin/common/components";
import type { NodeType } from "../../types";
import { useAcceptCertificateMutation } from "../../api/accept-certificate.mutate";

const Fingerprint: FC<{ label: string; value?: string | null }> = ({
    label,
    value,
}) => (
    <p>
        {label}
        <code className="block break-all text-xs" dir="ltr">
            {value}
        </code>
    </p>
);

export const CertificateAlert: FC<{ node: NodeType }> = ({ node }) => {
    const { t } = useTranslation();
    const accept = useAcceptCertificateMutation();

    if (!node.refused_fingerprint) return null;

    return (
        <Alert variant="destructive" className="my-3">
            <AlertTitle>{t("page.nodes.certificate-changed.title")}</AlertTitle>
            <AlertDescription className="flex flex-col gap-2">
                <p>{t("page.nodes.certificate-changed.desc")}</p>
                <Fingerprint
                    label={t("page.nodes.certificate-changed.known")}
                    value={node.certificate_fingerprint}
                />
                <Fingerprint
                    label={t("page.nodes.certificate-changed.new")}
                    value={node.refused_fingerprint}
                />
                <Button
                    variant="destructive"
                    disabled={accept.isPending || accept.isSuccess}
                    onClick={() => accept.mutate(node)}
                >
                    {t("page.nodes.certificate-changed.accept")}
                </Button>
            </AlertDescription>
        </Alert>
    );
};
