
export interface QuotaSettings {
    mode: "actual" | "allocated";
    traffic_limit: number | null;
    user_limit: number | null;
    expires_at: string | null;
    monthly: boolean;
    warning_percent: number;
}

export interface AdminQuota extends QuotaSettings {
    used_traffic: number;
    reserved_traffic: number;
    user_count: number;
    status: "active" | "warning" | "limited" | "expired" | "capacity";
}

export interface AdminType {
    quota?: AdminQuota | null;
    id: number;
    username: string;
    enabled: boolean;
    is_sudo: boolean;
    all_services_access: boolean;
    modify_users_access: boolean;
    service_ids: number[];
    subscription_url_prefix: string;
    users_data_usage: number;
}

