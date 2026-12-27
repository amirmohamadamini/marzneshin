
import { FC } from 'react'
import { NodeType, NodesStatus, NodesStatusBadge } from '../..'
import { Table, TableBody, TableCell, TableHead, TableRow } from '@marzneshin/common/components'
import { useTranslation } from 'react-i18next'
import { CertificateAlert } from './certificate-alert'


interface NodesDetailTableProps {
    node: NodeType
}


export const NodesDetailTable: FC<NodesDetailTableProps> = ({ node }) => {
    const { t } = useTranslation()
    return (
        <>
        <CertificateAlert node={node} />
        <Table>
            <TableBody>
                <TableRow >
                    <TableHead >
                        {t('name')}
                    </TableHead>
                    <TableCell >
                        {node.name}
                    </TableCell>
                </TableRow>
                <TableRow>
                    <TableHead >
                        {t('address')}
                    </TableHead>
                    <TableCell >
                        {node.address}:{node.port}
                    </TableCell>
                </TableRow>
                <TableRow>
                    <TableHead className="p-5">
                        {t('page.nodes.usage_coefficient')}
                    </TableHead>
                    <TableCell >
                        {node.usage_coefficient}
                    </TableCell>
                </TableRow>
                <TableRow>
                    <TableHead>
                        {t('status')}
                    </TableHead>
                    <TableCell>
                        <NodesStatusBadge status={NodesStatus[node.status]} />
                        {node.message && !node.refused_fingerprint && (
                            <p className="mt-1 text-sm">{node.message}</p>
                        )}
                    </TableCell>
                </TableRow>
                {node.certificate_fingerprint && (
                    <TableRow>
                        <TableHead>
                            {t('page.nodes.certificate_fingerprint')}
                        </TableHead>
                        <TableCell className="break-all font-mono text-xs" dir="ltr">
                            {node.certificate_fingerprint}
                        </TableCell>
                    </TableRow>
                )}
            </TableBody>
        </Table>
        </>
    )
}
