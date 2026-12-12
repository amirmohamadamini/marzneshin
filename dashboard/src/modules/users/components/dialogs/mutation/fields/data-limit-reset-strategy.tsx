import {
    FormControl,
    FormField,
    FormItem,
    FormLabel,
    FormMessage,
    Select,
    SelectTrigger,
    SelectContent,
    SelectItem,
    SelectValue,
} from '@marzneshin/common/components';
import { FC } from 'react'
import { useFormContext } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

interface DataLimitResetStrategyFieldProps { }

export const DataLimitResetStrategyField: FC<DataLimitResetStrategyFieldProps> = () => {
    const { t } = useTranslation()
    const form = useFormContext()
    return (
        <FormField
            control={form.control}
            name="data_limit_reset_strategy"
            render={({ field }) => (
                <FormItem className="w-full">
                    <FormLabel>{t('page.users.data_limit_reset_strategy')}</FormLabel>
                    <Select onValueChange={field.onChange} defaultValue={field.value}>
                        <FormControl>
                            <SelectTrigger>
                                <SelectValue placeholder={t("page.users.data_limit_reset_strategy")} />
                            </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                            <SelectItem value="no_reset">{t("none")}</SelectItem>
                            <SelectItem value="day">{t("daily")}</SelectItem>
                            <SelectItem value="week">{t("weekly")}</SelectItem>
                            <SelectItem value="month">{t("monthly")}</SelectItem>
                            <SelectItem value="year">{t("yearly")}</SelectItem>
                        </SelectContent>
                    </Select>
                    <FormMessage />
                </FormItem>
            )}
        />
    );
}
