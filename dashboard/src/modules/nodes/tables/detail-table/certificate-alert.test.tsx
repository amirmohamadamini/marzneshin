import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { NodeType } from "../../types";
import { CertificateAlert } from "./certificate-alert";

const mutate = vi.hoisted(() => vi.fn());
vi.mock("../../api/accept-certificate.mutate", () => ({
    useAcceptCertificateMutation: () => ({ mutate }),
}));
vi.mock("react-i18next", () => ({
    useTranslation: () => ({ t: (key: string) => key }),
}));

const node = {
    id: 7,
    name: "node",
    certificate_fingerprint: "a".repeat(64),
} as NodeType;

describe("CertificateAlert", () => {
    it("shows nothing while the certificate is the known one", () => {
        const { container } = render(<CertificateAlert node={node} />);
        expect(container.innerHTML).toBe("");
    });

    it("shows both certificates and accepts the new one", () => {
        const changed = { ...node, refused_fingerprint: "b".repeat(64) };
        render(<CertificateAlert node={changed} />);
        screen.getByText("a".repeat(64));
        screen.getByText("b".repeat(64));
        fireEvent.click(screen.getByRole("button"));
        expect(mutate).toHaveBeenCalledWith(changed);
    });
});
