import { NodeType } from "@marzneshin/modules/nodes";

export type ProtocolType =
    | "vless"
    | "vmess"
    | "trojan"
    | "shadowsocks"
    | "shadowsocks2022"

export interface InboundType {
    id: number;
    tag: string;
    protocol: ProtocolType;
    network: string;
    node: NodeType;
    tls: string;
    port?: number;
}

export type Inbounds = InboundType[];
