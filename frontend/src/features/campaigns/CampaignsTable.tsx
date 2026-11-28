import { Link } from 'react-router';

import type { CampaignListItem } from '@/api/types';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

import { CampaignFlags } from './CampaignFlags';
import { CampaignUrl } from './CampaignUrl';

/** Подпись значения в карточке на узком экране, где заголовки таблицы скрыты. */
function CellLabel({ children }: { children: string }) {
  return (
    <span aria-hidden className="mr-2 text-muted-foreground sm:hidden">
      {children}:
    </span>
  );
}

const CELL_CLASS = 'whitespace-normal max-sm:block max-sm:px-3 max-sm:py-1';

/**
 * Таблица кампаний; уже 640 px строки становятся карточками.
 * Роли заданы явно: смена `display` иначе лишает таблицу семантики.
 */
export function CampaignsTable({ campaigns }: { campaigns: CampaignListItem[] }) {
  return (
    <Table role="table" aria-label="Кампании" className="max-sm:block">
      <TableHeader role="rowgroup" className="max-sm:sr-only">
        <TableRow role="row">
          <TableHead role="columnheader">Название</TableHead>
          <TableHead role="columnheader">ID</TableHead>
          <TableHead role="columnheader">URL</TableHead>
          <TableHead role="columnheader">Статус</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody role="rowgroup" className="max-sm:block max-sm:space-y-2 max-sm:[&_tr:last-child]:border">
        {campaigns.map((campaign) => (
          <TableRow
            key={campaign.id}
            role="row"
            className="max-sm:block max-sm:rounded-lg max-sm:border max-sm:py-1"
          >
            <TableCell role="cell" className={CELL_CLASS}>
              <Link
                to={`/campaigns/${campaign.id}`}
                className="font-medium break-words underline underline-offset-4"
              >
                {campaign.name}
              </Link>
            </TableCell>
            <TableCell role="cell" className={CELL_CLASS}>
              <CellLabel>ID</CellLabel>
              {campaign.id}
            </TableCell>
            <TableCell role="cell" className={CELL_CLASS}>
              <CampaignUrl url={campaign.url} />
            </TableCell>
            <TableCell role="cell" className={CELL_CLASS}>
              <CampaignFlags campaign={campaign} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
