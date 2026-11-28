import type { OfferRow as OfferRowData } from '@/api/types';
import { TableCell, TableRow } from '@/components/ui/table';

export function OfferRow({ row }: { row: OfferRowData }) {
  return (
    <TableRow>
      <TableCell colSpan={6}>{row.name}</TableCell>
    </TableRow>
  );
}
