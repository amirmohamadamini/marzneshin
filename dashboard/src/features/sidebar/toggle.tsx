
import { Button } from '@marzneshin/common/components';
import { PanelRightClose, PanelRightOpen } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { FC } from 'react';

interface ToggleButtonProps {
    collapsed: boolean;
    onToggle: () => void;
}

export const ToggleButton: FC<ToggleButtonProps> = ({ collapsed, onToggle }) => {
    const { t } = useTranslation();
    const Icon = (collapsed ? PanelRightClose : PanelRightOpen);

    return (
        <Button aria-label={t("sidebar")} aria-expanded={!collapsed} className="p-2 bg-secondary-foreground border-2 text-primary-foreground dark:bg-secondary dark:text-primary" onClick={onToggle}>
            <Icon className="w-full h-full rtl:rotate-180" />
        </Button>
    );
};
