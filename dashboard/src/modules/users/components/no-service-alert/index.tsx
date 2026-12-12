import { useServiceAvailabilityQuery } from '@marzneshin/modules/services';
import { Link } from '@tanstack/react-router'
import { useTranslation } from 'react-i18next';
import {
    AlertCard,
} from '@marzneshin/common/components';

export const UsersNoServiceAlert = () => {
    const { t } = useTranslation();
    const { data: available, isSuccess } = useServiceAvailabilityQuery();
    return isSuccess && available === false && (
        <AlertCard
            title={t('page.users.services-alert.title')}
            desc={
                <>
                    {t('page.users.services-alert.desc')}
                    <Link className="m-1 font-semibold text-secondary-foreground" to="/services">{t('page.nodes.certificate-alert.click')}</Link>
                </>
            }
        />
    )
}

